# Branch archive (2026-11-29)

The repository keeps two branches: `main` and `gh-pages`, which GitHub Pages serves. Every other branch was retired on
2026-11-29 after the honesty audit. This index lets the branch names cited in `docs/evidence/` still resolve.

- **merged**: the branch tip is an ancestor of `main`, so all its commits are in `main`. It was deleted without a tag.
- **patch-equivalent**: every commit's patch is in `main` under another commit (`git cherry`). Tagged anyway.
- **unique**: it carries work `main` does not have: experiments, measured negatives, WIP and review snapshots on old bases.
  None was merged, because each is a decoding change or evidence on a stale tree and would have to be re-measured on `main`
  first. Tagged.

A tag is `archive/<branch>` and points at the branch tip. To restore one: `git switch -c <branch> archive/<branch>`.

**Update (2026-12-22):** the owner decided to delete all the `archive/` tags, these and the 960 of the branches retired on
2026-12-16, after a review (`docs/evidence/2026-12-22-archive-tags-review.md`). `docs/evidence/data/archive-tags.csv` maps
every tag to its commit and says where its work is in `main`. Once the tags are gone, the restore command above no longer
works: the commits that are not in `main` are in a git bundle that the owner keeps outside the repository, except the heads of
merged PRs, which GitHub also keeps (`git fetch origin refs/pull/<number>/head`). The notes and small tables that only these
branches had are in `docs/evidence/archive-tags/`.

| Branch | Status | Tip | Tag | Last commit | Subject |
|---|---|---|---|---|---|
| `research/corpus-routes` | unique | `f114f46de16b` | `archive/research/corpus-routes` | 2026-11-06 | Research: public CATPart corpus routes (wayfinder ticket #2) |
| `stage-3d-exporter-integration` | unique | `d832b86cb4c3` | `archive/stage-3d-exporter-integration` | 2026-11-11 | #34 stage-3d: the walk + identity laws shipped in the exporter (big form 0 -> 479 through  |
| `legacy/t3/stage11-subnode-phase-a` | unique | `b91492a1c0b0` | `archive/legacy/t3/stage11-subnode-phase-a` | 2026-11-13 | #34 stage-11 phase A: subnode-only-blocked population re-measured corpus-wide at the stage |
| `legacy/salvage/b2-b3-wip` | unique | `5e31b678e7b7` | `archive/legacy/salvage/b2-b3-wip` | 2026-11-18 | wip: B2 one-word shortfall and B3 rep-node pairing (unfinished) |
| `legacy/t3/6b400f3e` | unique | `d4d6e0cdace5` | `archive/legacy/t3/6b400f3e` | 2026-11-18 | Merge branch 'salvage/b2-b3-wip' into t3/6b400f3e |
| `t3/5ba499d2` | unique | `d3dd1a9640a1` | `archive/t3/5ba499d2` | 2026-11-20 | docs(evidence): measure the V5R26 name-table walk (48 docs, 1,568 names) |
| `t3/86911b27` | unique | `bf922f282513` | `archive/t3/86911b27` | 2026-11-20 | feat(surface): skip the chord-length band on the compact head |
| `t3/8920b5bd` | unique | `b5953c74e1fe` | `archive/t3/8920b5bd` | 2026-11-20 | docs(evidence): record the #69 display container gate |
| `t3/c25d25f5` | unique | `2a6dbd182cd2` | `archive/t3/c25d25f5` | 2026-11-21 | feat(composite): pin the 0x41/0x44 primitive to u16le with a u8 fallback (#66) |
| `marathon/w11-analytic-surfaces` | unique | `534c6c21fab5` | `archive/marathon/w11-analytic-surfaces` | 2026-11-22 | data(evidence): regenerate w11-analytic-files.csv with the corpus_path column (the parity  |
| `marathon/w15-e5-tail` | unique | `408f5682abbc` | `archive/marathon/w15-e5-tail` | 2026-11-22 | fix(geometry): filter the surface route's degenerate tessellation members |
| `marathon/w16-u4-curve-loops` | unique | `276aac83c29f` | `archive/marathon/w16-u4-curve-loops` | 2026-11-22 | marathon(w16): the U4 law measured on the three targets — exact reconciliation + the degen |
| `marathon/w18-halfread-wider` | unique | `2436d8113851` | `archive/marathon/w18-halfread-wider` | 2026-11-22 | evidence(w18): half-read-gated wider tie — measured NEGATIVE, no runtime change |
| `marathon/w19-stream-version` | unique | `78f01af2bf4a` | `archive/marathon/w19-stream-version` | 2026-11-22 | feat(geometry): stream-version census — no compressed sub-stream, no alternate stream head |
| `marathon/w26-empty-mesh-clusters` | unique | `7498d2ec9105` | `archive/marathon/w26-empty-mesh-clusters` | 2026-11-22 | feat(triage): w26 empty-mesh signature clustering + residual-carrier attack — taxonomy wit |
| `marathon/w27-submarino-residual` | unique | `c2e275640b75` | `archive/marathon/w27-submarino-residual` | 2026-11-22 | feat(geometry): W27 primary-loop member filter — degenerate members named, not counted |
| `marathon/w7b-head-ia` | unique | `09b3e2e18b12` | `archive/marathon/w7b-head-ia` | 2026-11-22 | feat(w7b): head_ia parity + Motor/failures diagnosis — 4 handoff patches, 10/10 micro-batc |
| `legacy/t3/2f652567` | unique | `4d77db3982bb` | `archive/legacy/t3/2f652567` | 2026-11-23 | feat(composite): recover the B2/B3 variant parts |
| `legacy/t3/b2-b3-variant-parts` | unique | `d22a126988db` | `archive/legacy/t3/b2-b3-variant-parts` | 2026-11-23 | feat(composite): recover the B2/B3 variant parts |
| `marathon/w21-visual-qa` | unique | `2d0886b33a1e` | `archive/marathon/w21-visual-qa` | 2026-11-28 | wip: trabajo sin commit conservado al retirar el worktree de T3 |
| `marathon/w24-gt-normalization` | unique | `22774291599f` | `archive/marathon/w24-gt-normalization` | 2026-11-28 | wip: trabajo sin commit conservado al retirar el worktree de T3 |
| `marathon/w28-facegp-extra-variant` | unique | `48b5e8832835` | `archive/marathon/w28-facegp-extra-variant` | 2026-11-29 | feat(w28): face-GP extra-variant records — A/A-51/B + b0 boundary |
| `retro/37-38-drift-check-gate` | patch-equivalent | `a17042a0f5fa` | `archive/retro/37-38-drift-check-gate` | 2026-11-10 | #38 local merge gate: scripts/check.sh mirrors CI + dispatch hard rule |
| `stage-4a-residue-family` | patch-equivalent | `5e5cb0b92756` | `archive/stage-4a-residue-family` | 2026-11-11 | #34 stage 4a-residue: the walk-mismatch families split - raw-array law cracks 35 |
| `t3/stage-3d-reconciliation` | patch-equivalent | `959d54cdd039` | `archive/t3/stage-3d-reconciliation` | 2026-11-11 | Stage-3d reconciliation note: d832b86 vs 1a5c4b4 (materially equivalent; discard, fold in  |
| `t3/e0-curve-entry-impl` | patch-equivalent | `014005d0cff1` | `archive/t3/e0-curve-entry-impl` | 2026-11-12 | #34 stage-10 observed A/B: all six declarations met — +4 dev passes (the 4 E0-b stores, 4/ |
| `t3/integrate-decode-laws-exporter` | patch-equivalent | `ca9e838a691c` | `archive/t3/integrate-decode-laws-exporter` | 2026-11-12 | #34 stage-5 review fixes: O1 u24be threshold pin (both directions), O2 per-rep no-pool-gro |
| `t3/integrate-raw-array-decode` | patch-equivalent | `a41844e9f64b` | `archive/t3/integrate-raw-array-decode` | 2026-11-12 | #34 stage-6 review N2 pins: _raw_nice boundaries (0.0 / 1e-6 floor / 1e7 ceiling / NaN) +  |
| `t3/integrate-stage8-locator-artifacts` | patch-equivalent | `4c0443d540ad` | `archive/t3/integrate-stage8-locator-artifacts` | 2026-11-12 | #34 stage-9 review corrections: S9-L2-split single-rep breakdown (47 pass / 9 empty / 4 no |
| `legacy/t3/csv-quoting-debt-repair` | patch-equivalent | `8c8760502033` | `archive/legacy/t3/csv-quoting-debt-repair` | 2026-11-13 | #34 close sequence CSV-quoting repair: the 6 landed claims CSVs re-quoted (30 rows had unq |
| `legacy/t3/dup-pin-all-unordered-tri-dedup` | patch-equivalent | `03adec3aed8d` | `archive/legacy/t3/dup-pin-all-unordered-tri-dedup` | 2026-11-13 | #34 stage-15 observed A/B: stage15-identity-export-files.csv committed (1,442 rows) — decl |
| `legacy/t3/element-space-beyond-pool` | patch-equivalent | `9c5bad8759bf` | `archive/legacy/t3/element-space-beyond-pool` | 2026-11-13 | #34 stage-13 wrap-up: the OBSERVED A/B — stage13-identity-export-files.csv committed; decl |
| `legacy/t3/empty-mesh-not-manifold` | patch-equivalent | `15ba3a85270c` | `archive/legacy/t3/empty-mesh-not-manifold` | 2026-11-13 | #34 stage-14 Phase A: the empty-mesh/not-manifold mechanism census + ceiling at a3edbab (P |
| `legacy/t3/stage10-pre-merge-review` | patch-equivalent | `2ba08b308fc8` | `archive/legacy/t3/stage10-pre-merge-review` | 2026-11-13 | #34 stage-10 pre-merge review: verdict MERGE, 4 non-blocking findings |
| `legacy/t3/stage11-pre-merge-review` | patch-equivalent | `4f982c7e1c61` | `archive/legacy/t3/stage11-pre-merge-review` | 2026-11-13 | #34 stage-11 pre-merge review: verdict MERGE, 2 non-blocking docs findings - C1-C4 re-deri |
| `legacy/t3/stage12-noncomposite-failclosed-census` | patch-equivalent | `dd77a58bda9a` | `archive/legacy/t3/stage12-noncomposite-failclosed-census` | 2026-11-13 | #34 stage-12 wrap-up: probe anchor runs write *-anchor.csv (an anchor run had clobbered th |
| `legacy/t3/stage12-pre-merge-review` | patch-equivalent | `934fa6d0b856` | `archive/legacy/t3/stage12-pre-merge-review` | 2026-11-13 | #34 stage-12 pre-merge review: verdict MERGE, 2 non-blocking docs findings - C1-C6 re-deri |
| `legacy/t3/stage13-pre-merge-review` | patch-equivalent | `8cac7e8a488c` | `archive/legacy/t3/stage13-pre-merge-review` | 2026-11-13 | #34 stage-13 pre-merge review: verdict MERGE - C1-C6 all re-derived with own walkers (part |
| `legacy/t3/stage14-pre-merge-review` | patch-equivalent | `2c834c55edad` | `archive/legacy/t3/stage14-pre-merge-review` | 2026-11-13 | #34 stage-14 pre-merge review: verdict MERGE - C1-C6 re-derived with own walkers (A/B cmp  |
| `legacy/t3/stage15-pre-merge-review` | patch-equivalent | `18e5fb12ad60` | `archive/legacy/t3/stage15-pre-merge-review` | 2026-11-13 | #34 stage-15 pre-merge review: verdict MERGE (own walkers re-derive C1-C6: live A/B cmp-id |
| `legacy/t3/subnode-index-absorption` | patch-equivalent | `3ea96a4f9306` | `archive/legacy/t3/subnode-index-absorption` | 2026-11-13 | #34 stage-11 Phase A: corpus-wide subnode-only-blocked population at the stage-10 baseline |
| `legacy/t3/br3-curve-implementation` | patch-equivalent | `b75d02e5c5f5` | `archive/legacy/t3/br3-curve-implementation` | 2026-11-17 | fix(brep): BR3 review fixes - committed rows for prose figures, honest denominators, offse |
| `legacy/t3/implement-br2-planar-loops` | patch-equivalent | `87de16380937` | `archive/legacy/t3/implement-br2-planar-loops` | 2026-11-17 | fix(brep): BR2 review fixes - store-class claims rows, prose-artifact drift (Ticket #54 re |
| `p4/reference-plane-negative` | patch-equivalent | `14bceb631447` | `archive/p4/reference-plane-negative` | 2026-11-29 | docs(evidence): reference-plane negative re-measured corpus-wide |
| `t3/curve-entry-analysis` | merged | `fe961446f46b` | — | 2026-11-12 | #34 stage-4a analysis (re-dispatch): U4 curve-entry corpus analysis on the post-3a baselin |
| `t3/g6-stage8-mixed-float-68-stores` | merged | `fa6c954f5fea` | — | 2026-11-12 | #34 stage-8 mixed-write stream decode: the committed laws on FULL node windows parse 82/93 |
| `t3/research-multi-part-container-decode` | merged | `8128299b1d9d` | — | 2026-11-12 | #34 stage-7 U3-variant multi-part container decode: the 93 fail-closed stores measured (1  |
| `t3/review-stage-6-integration` | merged | `cf86d5893f85` | — | 2026-11-12 | Stage-6 review: verdict MERGE, 0 blocking objections (2 non-blocking + base-ref correction |
| `t3/stage5-decode-laws-review` | merged | `aafccf7a20e5` | — | 2026-11-12 | #34 stage-5 pre-merge review: verdict MERGE (3 objections: u24be guard negative pin, per-r |
| `t3/stage9-pre-merge-review` | merged | `c59b6ed19182` | — | 2026-11-12 | Stage-9 pre-merge review: verdict MERGE — all six amended declarations verified by indepen |
| `foundation/w2-earclip` | merged | `065634b61fa0` | — | 2026-11-22 | marathon(w2): deterministic 2D ear clipper for planar loop triangulation, Python+Rust pari |
| `marathon/w1-composite` | merged | `6e3c8fb4c1bc` | — | 2026-11-22 | marathon(w1): quote the delta row's note field (CSV composability gate) |
| `marathon/w10-notmanifold-tail` | merged | `6cfa4da53d0f` | — | 2026-11-22 | marathon(w10): evidence — the tail claims CSV + the progress note |
| `marathon/w12-inverse-oracle` | merged | `f481106fa03b` | — | 2026-11-22 | w12: gate note — local verifications recorded; orchestrator's in-flight check.sh not dupli |
| `marathon/w13-d2d2-sweep` | merged | `dec95cf07f37` | — | 2026-11-22 | marathon(w13): d2 d2 XX / 30 04 XX sibling sweep — measured negative, 0 closable siblings, |
| `marathon/w14-viewer-catia` | merged | `339525ab3454` | — | 2026-11-22 | marathon(w4): corpus-wide no-surface parity — 252/252 (14 fires + 209 display rows with th |
| `marathon/w17-head-record` | merged | `4b1f35d65180` | — | 2026-11-22 | marathon(w17): the progress note — both fronts' measured A/B + the container front's hit-f |
| `marathon/w1b-notmanifold-dedup` | merged | `11a7230bc593` | — | 2026-11-22 | marathon(w1b): the multi-region second chance — per-period vertex regions resolve the not- |
| `marathon/w2-brep-mesh` | merged | `065634b61fa0` | — | 2026-11-22 | marathon(w2): deterministic 2D ear clipper for planar loop triangulation, Python+Rust pari |
| `marathon/w20-dodge-routing` | merged | `334b76dfadea` | — | 2026-11-22 | w20: dodge routing verdict — cross-unit, cross-tessellation, no parser-side fix |
| `marathon/w22-viewer-catia` | merged | `8d0855345127` | — | 2026-11-22 | docs(w22): evidence — bodies sample CSV, viewer screenshots, W22 progress note |
| `marathon/w23-assembly-residual` | merged | `4134c43e1aa1` | — | 2026-11-22 | marathon(w9): evidence note + progress log; law C bounded by law R (dated addendum) |
| `marathon/w25-materials` | merged | `8d0855345127` | — | 2026-11-22 | docs(w22): evidence — bodies sample CSV, viewer screenshots, W22 progress note |
| `marathon/w2b-element-region` | merged | `a5fb775fef5b` | — | 2026-11-22 | marathon(w2b): U3 element region vs normal oracle - negative (law-based, not table-based) |
| `marathon/w3-e5-algebra` | merged | `d4a1fbc6ce57` | — | 2026-11-22 | marathon(w3): final progress — pushed, A/B committed figures |
| `marathon/w4-bagrep-spectree` | merged | `339525ab3454` | — | 2026-11-22 | marathon(w4): corpus-wide no-surface parity — 252/252 (14 fires + 209 display rows with th |
| `marathon/w5-assemblies` | merged | `d700b6d8b387` | — | 2026-11-22 | marathon(w5): law C - shared connector bodies refuse, oracle-backed identity, parity |
| `marathon/w6-laya-oracle` | merged | `d5975aeea5cc` | — | 2026-11-22 | feat(triage): W6 oracle metrics + visual-QA negative + distilled head; evidence note |
| `marathon/w7-speed-oracle` | merged | `dae7dd15831e` | — | 2026-11-22 | docs(evidence): W7 speed-oracle note + progress doc, candidatos-762 measured rows |
| `marathon/w8-unclassified` | merged | `611d5e1bf9df` | — | 2026-11-22 | docs(evidence): W8 note + progress, corpus-wide signature taxonomy + head sweep |
| `marathon/w9-step-assemblies` | merged | `4134c43e1aa1` | — | 2026-11-22 | marathon(w9): evidence note + progress log; law C bounded by law R (dated addendum) |
| `audit/honesty` | merged | `6513729f563c` | — | 2026-11-29 | docs(heldout-v2): baseline B's L1 is 319/319 by construction (census 780/783 = 99.62%); no |
| `eval/w28-on-main` | merged | `030e6e6b3626` | — | 2026-11-29 | chore(fitness): record the W28 accepted run: L2 dev 1,249/1,381 (90.44%), held-out flat; R |

## Uncommitted worktree state (agentvm2)

Three agentvm2 worktrees held uncommitted changes when their branches were
retired. Each was committed as-is on top of its branch tip and tagged; none
was reviewed or merged:

| Tag | Branch | Content |
|---|---|---|
| `archive/wip/marathon/w15-e5-tail` | `marathon/w15-e5-tail` | 6 files, +2,858 lines |
| `archive/wip/marathon/w27-submarino-residual` | `marathon/w27-submarino-residual` | 5 files (+510/−98), including `src/catpart/geometry/composite.py` and `port/src/geometry/composite.rs` |
| `archive/wip/marathon/w3-e5-algebra` | `marathon/w3-e5-algebra` | 2 evidence CSVs (+11/−50) |

T3 orchestration checkpoint refs (`refs/t3/...`) in the agentvm2 clone are tool
internals, not branches, and were left alone.
