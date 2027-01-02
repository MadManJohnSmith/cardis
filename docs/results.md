# Full results

Every figure the [README](../README.md) quotes, with the run that measured it
and the evidence behind it. Each figure carries its run date; newer work on
`main` is not counted until a run measures it.

## Summary

Every figure is measured on a public corpus, carries its run date, and links
to the committed evidence behind it.

| Capability | Result | Measured | Evidence |
|---|---|---|---|
| **L1** metadata and containers (`catpart-inspect`) | **1,745/1,751** Dev files (99.66%) · held-out **73/73** | run `20270102T000934Z-9879c2`, 2027-01-02 | [format docs](format/README.md) |
| **L2** mesh export (`catpart-export`, binary PLY) | **1,305/1,381** Dev parts (94.50%) · held-out **61/61** | run `20270102T000934Z-9879c2`, 2027-01-02 | [run note](evidence/2026-12-11-l2-full-xyz-run.md) |
| **L2** on never-seen parts (held-out v2, 26 owners) | **292/319 (91.54%)** | run `20261129T180334Z-7897bb`, 2026-11-29 | [held-out v2](design/heldout-v2.md) |
| **Python ≡ Rust ≡ WASM** parity | native Rust **3,266/3,266**, browser WASM **1,442/1,442** parts. A WASM build of `main` (`b22f1561`) matched Python on **1,381/1,381** Dev parts on 2026-12-25. On 2026-12-21 it was 1,376, and the other 5 had a different `triangle_count` ([#1141](https://github.com/MadManJohnSmith/cardis/issues/1141)). The site viewer was initially published from that build ([#1309](https://github.com/MadManJohnSmith/cardis/issues/1309)) and has since been rebuilt; awaiting a new Dev parity run | `93760ce`, 2026-11-29; `b22f1561`, 2026-12-25 | [parity](evidence/2026-11-29-phase3-dup-pin-ablation.md#3-parity-on-the-full-corpus-agentvm2) · [rows of 2026-12-25](evidence/data/wasm-parity-b22f1561-dev.csv), [rows of 2026-12-23](evidence/data/wasm-parity-8fbe223d-dev.csv), [rows of 2026-12-21](evidence/data/wasm-parity-2026-12-21-dev.csv) (they compare the triangle arrays; [dyn-829](evidence/2026-12-15-dyn-829-n603-polyline-display.md#parity) found that the count differs) |
| **L3** B-rep construct coverage | **23/23** classes resolved: 21 decoded · 2 negative · 0 open | run `20270102T000934Z-9879c2`, 2027-01-02 | [close-out](evidence/2026-11-18-phase7-close.md), [SRF-05](evidence/2027-01-01-dyn-973-srf05-l3-claims.md) |
| **Exact STEP solids** (research, opt-in) | **1,151/1,381** Dev parts (83.35%) | dyn-980, 2027-01-01 | [progress](exact-step-progress.md) |
| **CATIA face fidelity** on TR-1700 (Issue #83) | **0/9** STEP files above 50% matched faces (target 5/9) | dyn-859, 2026-12-21 | [note](evidence/2026-12-21-dyn-859-n502-issue83-rerun.md) |

**How to read these numbers**

- **L2 is a sanity gate, not geometric fidelity.** A pass means the part
  produced a non-empty manifold mesh. 47 passing Dev parts declined geometry
  and 740 depend on the `dup-pin` inference;
  see [What an L2 pass means](#what-an-l2-pass-means-quality-breakdown).
- **Exact STEP is a separate research track.** The per-part Rule 3 volume
  tolerance means a pass is not tight volume agreement, and an exact solid
  does not imply that its faces match CATIA's.
- **Baselines are never mixed.** The legacy held-out set is one repository;
  held-out v2 is 319 parts from never-seen repositories, measured once.

## How the numbers are kept

The L1 badge on the README is the fitness headline (one headline per level,
ADR-0001), read from the `gh-pages` endpoint and refreshed locally by
`scripts/publish_fitness.py`, never in CI (ADR-0003). The accepted-run series
for L1 and L2 lives in `fitness/history.jsonl` (append-only) and
`fitness-history.json`. Metrics move only through an accepted no-regret
fitness run. The corpus itself is never committed: the repository and the
public site carry file metadata (sha256, source URL, license), not file bytes.

## Exact STEP: three scoreboards, never combined

*Dev 2027-01-01 · TR-1700 2026-12-21*

The project measures whether decoded CATIA geometry can produce exact,
OCCT-valid STEP solids. This work is separate from the shipped faceted mesh
export.

| Measure | Latest measured result | What it means |
|---|---|---|
| Whole Dev corpus (1,381 parts) | **1,151 exact of 1,381 (83.35%)**, measured 2027-01-01 (dyn-980, `main` e814a16d) under the current Rule 1 contract: 124 parts gained and 1 lost (`a380a2c5ed10`, a false exact removed on purpose) against dyn-939, which measured 1,028/1,381 (74.44%) on 2026-12-25. dyn-938 measured 962/1,381 (69.66%) on 2026-12-24. dyn-936 measured 938/1,381 (67.92%) on 2026-12-23. dyn-930 measured 886/1,381 (64.16%) earlier that day. dyn-890 measured 739/1,381 (53.51%) on 2026-12-22. N-401 measured 609/1,381 (44.10%) on 2026-12-13. dyn-125 measured 530/1,381 (38.38%) on 2026-12-09. Historical wave 5 was 502 (36.35%) under the earlier contract. | 150 exact parts have more than one solid; the scan for a hole written as a solid was not repeated for this run. The applied Rule 3 volume tolerance is per-part (max 0.250000): 807 exact rows have a relative volume error above 1e-4 and 163 carry an applied tolerance above 0.1 (none 1.0 or more): a pass is not tight volume agreement ([dyn-980 note](evidence/2027-01-01-dyn-980-exact-dev.md), [parts CSV](evidence/data/dyn980-dev-parts.csv); earlier [dyn-939 note](evidence/2026-12-25-dyn-939-dev-rerun.md), [parts CSV](evidence/data/dyn939-dev-parts.csv); [dyn-938 note](evidence/2026-12-24-dyn-938-dev-rerun.md), [parts CSV](evidence/data/dyn938-dev-parts.csv); [dyn-936 note](evidence/2026-12-23-dyn-936-dev-rerun.md), [parts CSV](evidence/data/dyn936-dev-parts.csv); [dyn-930 note](evidence/2026-12-23-dyn-930-dev-rerun.md), [parts CSV](evidence/data/dyn930-dev-parts.csv); [dyn-890 note](evidence/2026-12-22-dyn-890-dev-rerun.md), [parts CSV](evidence/data/dyn890-dev-parts.csv); [N-401 note](evidence/2026-12-13-n401-dev-rerun.md), [parts CSV](evidence/data/n401-dev-parts.csv); [dyn-125 note](evidence/2026-12-09-dyn-125-current-rule1-dev.md), [parts CSV](evidence/data/dyn-125-dev-parts.csv)). The wave-5 comparison is observational, not causal. |
| Opt-in record-set probe | Historical bounded probe: the dyn-81 run recorded **92/92 candidates + 2 controls** passing Rules 1–3; 984 emitted faces across 94 rows ([note](evidence/2026-12-08-dyn-81-record-set-exact.md), [summary CSV](evidence/data/dyn81-record-set-exact-summary.csv)). | Not a corpus figure: these are 94 record-set rows, not 94 corpus parts or proof that record sets are CATIA bodies. It predates the corrected Rule 1 and has not been rerun. |
| TR-1700 / Issue #83 | **Latest committed verdict (dyn-859, 2026-12-21): 0/9 STEP files** exceeded 50% matched oracle faces (strict and half-cylinder metrics). Half-cylinder matched **16,921/442,668 faces (3.82%)**, from 14,098 (3.18%) in the wave-6 run of 2026-12-07. Target: at least 5/9 ([dyn-859 note](evidence/2026-12-21-dyn-859-n502-issue83-rerun.md), [summary CSV](evidence/data/n502-issue83-rerun-summary.csv); [wave-6 note](evidence/2026-12-07-issue83-wave6-reeval.md)). | Measured under the current Rule 1 contract. 376 of the 710 STEP-part assignments export. In `MD-Medio-Stern`, most of the faces that exported products miss are not in the CATParts ([dyn-868](evidence/2026-12-21-dyn-868-n503-exported-unmatched.md)). The owner keeps the matcher as it is, so #883 and #884 are closed as a negative. Exact-solid validity does not imply oracle-face matching. |

The L3 quadrics (cylinders, cones, spheres) counted as "decoded" are
recognized from the tessellation, not read as exact B-rep records; the
Phase 7 close-out baseline of 0/1,442 exact STEP solids (2026-11-18) is
historical. Definitions, the changes merged to `main` and next steps are on
the [exact STEP progress page](exact-step-progress.md).

**What the 1,151 counts.** The run measured `main` at `e814a16d`, Dev only; several changes
separate it from dyn-939, in the emitter and in the validator (the chord volume tolerance is now capped at 0.25,
and Rule 3 counts closed shells only); the [note](evidence/2027-01-01-dyn-980-exact-dev.md#what-changed-in-the-validator-since-dyn-939) credits none.

**What the 1,028 of dyn-939 counted.** The run measured `main` at `b22f1561` (**before** PR #1243).
Against dyn-938, it adds three PRs:
[#1306](https://github.com/MadManJohnSmith/cardis/pull/1306) (stored and framed
solids, large faces, face bounds, 300 s limit and dyn-893; subsuming #1299,
#1297 and #1298, with #1264 reverted),
[#1307](https://github.com/MadManJohnSmith/cardis/pull/1307) (viewer and WASM
overflow fixes; subsuming #1304) and
[#1308](https://github.com/MadManJohnSmith/cardis/pull/1308) (strips asked once,
#1294).

**What the 962 of dyn-938 counted.** The run measured `main` at `515494d1`. Against dyn-936, it adds
two PRs. [#1290](https://github.com/MadManJohnSmith/cardis/pull/1290) corrects the walk
over planar caps with openings.
[#1291](https://github.com/MadManJohnSmith/cardis/pull/1291) joins two changes: the search
for a point on an edge between two tangent faces always ends, and a free-form face can
take the surface patch that the file stores for it. The new rules for stored patches run
only in the last try, after the earlier ones are refused, so a part that is exact before it
does not take them. #1291 had L2 on all Dev ([rows](evidence/data/ab-0ad7143-f0e952c-all-dev.csv)) and
the exact sample of 200 parts
([rows](evidence/data/ab-0ad7143-f0e952c-dyn126-regression-200.csv)), with no part lost.

**What the 938 of dyn-936 counted.** The run measured `main` at `8fbe223d`. Against dyn-930, it adds
two joined PRs. [#1271](https://github.com/MadManJohnSmith/cardis/pull/1271) has nine, among them
walls of thin raised shapes, stored cones and cylinders, extruded walls, sides that are
one point, cone tips, every facet record of the file, and a proof that no simple surface
fits a face. [#1284](https://github.com/MadManJohnSmith/cardis/pull/1284) has six, and the
one with the most exact parts writes the stored tori whose tube crosses their own axis.
Both had L2 on all Dev and the exact sample of 200 parts, with no part lost: #1271 on
[L2](evidence/data/ab-3806aa7-acdbf5d-all-dev.csv) and [the 200](evidence/data/ab-3806aa7-acdbf5d-dyn126-regression-200.csv),
#1284 on [L2](evidence/data/ab-99b6f9d-402110e-all-dev.csv) and
[the 200](evidence/data/ab-99b6f9d-402110e-dyn126-regression-200.csv).

**What the 886 of dyn-930 counted.** The run measured `main` at `06db4053`. Against dyn-890,
these changes had their own exact comparison, and lost no exact part in it. For the
second try and the stored fillets, that is the regression sample of 200 parts; for
the others, the parts that they touch:
[faces that had the wrong surface](evidence/2026-12-22-dyn-887-n443-wrong-surface.md);
[a second try with the surfaces that the file stores](evidence/2026-12-22-dyn-900-stored-surface-retry.md);
[strips of one stored patch as one face](evidence/2026-12-22-dyn-899-parameter-lines.md);
[the B-spline surfaces in wide records](evidence/2026-12-22-dyn-903-wide-surface-records.md);
[the fillets that the file stores](evidence/2026-12-22-dyn-904-framed-sweeps.md);
[faces made of facets on their stored surface](evidence/2026-12-22-dyn-905-facet-repair.md);
[corners past a line of contact](evidence/2026-12-22-dyn-920-wire-direction.md);
and [the rebuilt streams](evidence/2026-12-22-dyn-919-whole-streams.md).
Some of those gains overlap, so their sum is not the 149 of the run.

**What the 739 of dyn-890 counted.** That run measured `main` at `4b950a4f`, so it counts
every change merged between N-401 and that commit. These had their own
comparison, on the parts they touch, and lost no exact part
except where it says so: [N-428](evidence/2026-12-13-n428-store-seed-faces.md),
[N-475](evidence/2026-12-14-n475-bspline-loops.md) and
[N-472](evidence/2026-12-14-n472-closed-chain-split.md) (+10 together);
[N-452](evidence/2026-12-21-n452-kernel-invalid-wires.md),
[N-453 and N-454](evidence/2026-12-21-n453-n454-seam-and-caps.md) (+10);
[every record of the clean facet route](evidence/2026-12-21-dyn-863-clean-store-facets.md) (+36);
[the cavities that the file stores](adr/0012-the-file-winding-says-what-is-a-cavity.md) (+1);
[the B-spline that the file stores](evidence/2026-12-22-dyn-882-n429-generic-bspline-fit.md) (+8);
and [every face of the see-body records](evidence/2026-12-22-dyn-883-seebody-face-chain.md)
(33 gained, 1 lost).
The other parts gained were not
traced to one change. The part lost has a sheet apart from the solid, which the
older mesh did not have ([#1204](https://github.com/MadManJohnSmith/cardis/issues/1204)).

**Accepted run `20261226T015858Z-7b6820` (2026-12-26).** Measured on `main` at
`17a83881` (Dev + held-out v1; held-out v2 untouched). Compared with
`20261212T020324Z-9a461f`, L2 Dev rose from 1,280 to **1,297/1,381 (93.92%)**
(+17 gained, 0 lost; held-out **61/61**), including the four 2026-12-21 changes
below and later merges:

| Change | L2 | Comparison |
|---|---:|---|
| E5 index inside `CATTTRSCont` ([dyn-857](evidence/2026-12-21-dyn-857-e5-catttrscont-index.md)) | +2 | [rows](evidence/data/ab-27da570-98bb8e8-all-dev.csv) |
| Face records of `CATSurfacicRep` ([dyn-858](evidence/2026-12-21-dyn-858-face-gp-law.md)) | +2 | [rows](evidence/data/ab-95969ad-b7cfa0d-all-dev.csv) |
| Early-V5 record chain ([N-220](evidence/2026-12-21-c810-early-brep.md)) | +8 | [rows](evidence/data/ab-ca60870-54bda46-all-dev.csv) |
| `0xf1` fillets of kind 2 ([dyn-862](evidence/2026-12-21-dyn-862-n250-f1-kind2-route.md)) | +1 | [rows](evidence/data/ab-609dbd3-f68b228-all-dev.csv) |

The run also records two reported, non-gating fields for the first time in an
accepted row:

- **L2 coverage proxy (#78):** Dev `parts=1,297`, `unmeasured=0`,
  `area_mm2_sum=188,166,791,896.29865`, **`area_density_sum=1366.237042`**,
  `area_density_median=1.013143`, `used_vertex_fraction_median=1.0`
  (held-out `parts=61`, `area_density_sum=75.729489`).
- **Round-trip byte identity (#891):** Dev **1,496/1,751 (85.44%)**,
  `differs=0`, `refused=255` (`geometry-stream` 149, `tail-catalog` 100,
  `header` 6); held-out **73/73 (100.00%)**.

  A later measurement of the whole Dev split on `main` `79e6d03b`, not an
  accepted row, rewrites **1,745 of 1,745** CATIA files byte-identical; the
  other 6 Dev rows lack the CATIA magic
  ([note](evidence/2027-01-01-n84-full-dev-roundtrip.md)).


**Accepted run `20270102T000934Z-9879c2` (2027-01-02).** Measured on `main` at
`bbdfe77d` (Dev + held-out v1; held-out v2 untouched). Compared with
`20261226T015858Z-7b6820`, L2 Dev rose from 1,297 to **1,305/1,381 (94.50%)**
(+8 gained, 0 lost: `6f71ac5eba3f`, `740a5d6654eb`, `8497f19a04c4`,
`bad44bdf52f5`, `ca047ae9ad9e`, `cab3b6f2e49a`, `e0bacb7ff69e`,
`e2e24efd2331`; held-out **61/61**). The gains are not traced to one change
each. L3 moves from 20 to 21 decoded through SRF-05
([dyn-973](evidence/2027-01-01-dyn-973-srf05-l3-claims.md)).

- **Adjusted L2 (reported, non-gating):** **1,380/1,381**, up from 1,345 on
  the previous run. It credits 75 documented negatives; the 27 added since
  that run are the `negative` rows of
  [dyn-910](evidence/data/dyn-910-l2-parts-left.csv). The raw rate is the
  headline and the ceiling below is unchanged.
- **L2 coverage proxy (#78):** Dev `parts=1,305`, `unmeasured=0`,
  `area_mm2_sum=188,167,306,848.09625`, **`area_density_sum=1375.992046`**,
  `area_density_median=1.013311`, `used_vertex_fraction_median=1.0`
  (held-out `parts=61`, `area_density_sum=75.982955`).
- **Round-trip byte identity (#891):** Dev **1,745/1,751 (99.66%)**,
  `differs=0`, `refused=6` (`header`); held-out **73/73 (100.00%)**.


## What an L2 pass means: quality breakdown

*Dev, 1,381 parts*

In the accepted run all 76 L2 failures are parts with **no mesh at all**. An L2
pass therefore means "the part produced a non-empty mesh"; it does not
measure completeness or distance to the real geometry. Classes are exclusive
(each part counted once). L2 status and quality categories come from accepted
run `20270102T000934Z-9879c2`; loss and inference come from the export
summary's `quality` block on the same `src/`, the same definition the
viewer's badge uses.

| Class | Parts | Share |
|---|---:|---:|
| Pass, `quality` complete: nothing declined, nothing inferred | 563 | 40.8% |
| Pass, declined geometry only | 2 | 0.1% |
| Pass, `dup-pin` inferred welds only | 695 | 50.3% |
| Pass, declined geometry **and** `dup-pin` welds | 45 | 3.3% |
| Fail (`empty-mesh` 54, `empty-geometry-store` 15, `missing-geometry-store` 7) | 76 | 5.5% |
| **Total** | **1,381** | 100% |

Overlapping views of the same rows: 47 passing parts declined geometry
(2 + 45) and 740 rely on `dup-pin` welds (695 + 45).

**Two counts, two definitions.** The 47 are parts whose `quality` block names
any declined unit, including curve-entry loops with no coordinates and refused
route records, which have no measurable area. The honesty audit's earlier
"121" used a different set of warning classes (it counted
`unused-pool-vertices` and degenerate `members-filtered` warnings, which lose
no surface, and left out refused route records); the current count
supersedes it. `dup-pin` welds a curve-entry skip slot to the preceding
written vertex; its own evidence rates it 95.6% on the loops that can be
checked, and 90.4% of the welded loops cannot be checked
([curve-entry analysis](evidence/2026-11-12-curve-entry-analysis.md)).

**External references.** Only two references are the same tessellation as
their part (Audi R8, Ducati Motor). On the current decoder both are complete
to within 1 mm: **net missing area 0.02% (Audi) and 0.00% (Ducati)**. These
figures hold **only for those two parts**; elsewhere the 47 parts above
declined geometry and the 82 W26/W28 see-body parts (one repository) have no
oracle at all. Surface distance ours→ref is p95 0.00026 / max 0.00099 mm
(Audi) and p95 0.000035 / max 0.00081 mm (Ducati); ref→ours max is 18.5 mm on
Audi, at the 15 reference triangles the export lacks. With `dup-pin` disabled
they would miss **21.54% and 6.56%**. Every triangle the weld adds is an exact
reference triangle (57,498/57,498 and 22,367/22,367; the earlier "73–77%" was
W12's 1 µm rounding key, see
[Phase 4](evidence/2026-11-29-phase4-fidelity-and-laws.md)).
Corpus-wide, the weld moves L2 by one part (1,247 → 1,246, measured before
W28) but carries 28.2% of the triangles of the dev parts that use it and 625
of their closed shells
([Phase 3 ablation](evidence/2026-11-29-phase3-dup-pin-ablation.md); the
12–17% missing figures published earlier were measured on the 2026-11-22
tree, before the 4-bit law and W26).

**Declined area.** Declined geometry is measured in mm² as `F_int`, an upper
bound on missing area: 53 of 1,352 exporting Dev parts decline any (from the
2026-11-29 audit run; the current fitness report does not recompute it). It is
published as a distribution, because its tail holds misread records the guard
was right to refuse. Which decoding rules count as `law` (≥ 5 adopting parts
from ≥ 2 repositories) and which as `candidate` is recorded per rule, with the
measured adopters. Dodge Challenger is an `invalid-oracle` and is not scored
([Phase 4](evidence/2026-11-29-phase4-fidelity-and-laws.md)).


## L2 by CATIA version

*Dev*

| Version | Parts | Pass | Pass % | Clean | Declined only | `dup-pin` only | Declined + `dup-pin` | No mesh |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| R19–R21 | 948 | 935 | 98.6% | 244 | 0 | 646 | 45 | 13 |
| R15–R18 | 158 | 127 | 80.4% | 101 | 0 | 26 | 0 | 31 |
| No CNEXTINFOS marker (154 carry pre-R15 V5R8–R14 tokens) | 240 | 209 | 87.1% | 193 | 1 | 15 | 0 | 31 |
| R23–R24 | 30 | 29 | 96.7% | 22 | 1 | 6 | 0 | 1 |
| R25+ (R25, R26, R28, R32) | 5 | 5 | 100% | 3 | 0 | 2 | 0 | 0 |
| **All** | **1,381** | **1,305** | **94.50%** | **563** | **2** | **695** | **45** | **76** |

**Version blind spot:** modern releases are barely represented. R25–R32 total
**5 parts (6 files) in Dev and none in held-out**, and there is **no coverage
of R33–R35** (V5-6R2023 and later). Within R15–R18, R18 alone passes 14/29
(48.3%).


## Two baselines, never mixed

*legacy held-out and held-out v2*

| Baseline | Population | L1 | L2 | Run |
|---|---|---:|---:|---|
| **A, legacy** | Dev 1,381 parts; held-out 61 parts, one repository (Motor-V6, R20/R21) | Dev 1,745/1,751; held-out 73/73 | Dev **1,249/1,381 (90.44%)**; held-out **57/61 (93.44%)** | `20261129T192008Z-6b280b` |
| **B, held-out v2** | 319 never-seen parts, 26 owners, frozen 2026-11-29; 72 of them R25–R32 | 319/319 (by construction: the census excluded the 3 of 783 candidates that failed L1, a census L1 rate of 780/783 = 99.62%) | **292/319 (91.54%)** | `20261129T180334Z-7897bb` (once, read-only) |

The current L2 held-out figure (61/61) is the same one-repository population
as baseline A (`Guilherme115/Motor-V6`, R20/R21 only, 61 of 1,442 parts =
4.2%).

Baseline B by band:

| Band | L2 pass |
|---|---:|
| R25–R32 | 67/72 |
| R22–R24 | 29/29 |
| R19–R21 | 168/182 |
| R18 | 6/6 |
| R15–R17 | 19/20 |
| pre-R15 tokens | 3/3 |
| no marker | 0/7 |

Its 27 failures are 13 `empty-mesh`, 8 `empty-geometry-store`, 4
`missing-geometry-store` and **2 `not-manifold`**. That last class appears in
no baseline A row. Of B's 292 passes, `quality` is `complete` on 103,
`inferred` on 166, `partial+inferred` on 20 and `partial` on 3. Baseline B was
measured once and no code or rule was changed from its results. R33–R35 remain
untested: no source was found ([held-out v2](design/heldout-v2.md)).
Held-out v2 files, like the corpus, are used locally only; the repository and
the public site carry their metadata (sha256, source URL, license) and none of
their bytes.


## Ceiling, assemblies and other notes
- The L2 population is parts-only: sampled products carry no geometry stores
  (0/37, documented negative,
  [geometry payloads](evidence/2026-11-08-geometry-payloads.md)).
- Of the 76 failing Dev parts, 48 are documented negatives: 44 hold only
  unbounded reference planes (no surface to mesh) and 4 are non-CATPart stubs.
  The honest Dev ceiling under the current definition is therefore
  1,333/1,381 = 96.52%, a measured ceiling, not a result, and the denominator
  is not redefined
  ([dyn-129 census](evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md),
  [reference-plane negative](evidence/2026-11-29-reference-plane-only.md)).
  That bound is not tight: a later census found no model face in 76 Dev parts
  ([dyn-948](evidence/2027-01-01-dyn-948-l2-no-face-census.md), read again with
  committed scanners in
  [dyn-983](evidence/2027-01-01-dyn-983-l2-no-face-rescan.md)). It does not change the published ceiling or any credited set.
- Phase 4 closed on 2026-11-13 at the re-adjusted bar of 74.80% (original bar
  80%); the bar was set to the measured ceiling at the time
  ([close-out](evidence/2026-11-13-phase4-close.md)). The accepted run of
  2026-12-12 added 31 Dev and 4 held-out passes with 0 regressions against the
  2026-11-29 baseline.
- **Assembly viewer.** P4 Assembly Bar met on the 2026-11-16 acceptance set
  ([bar](evidence/2026-11-14-p4-assembly-bar.md),
  [spec](specs/phase6-assembly-viewer-spec.md)). Transforms decode as
  `[tx, ty, tz, qw, qx, qy, qz]` (f64le, w-first quaternion). The S42 preview
  shows 756 reachable unique part meshes from a prebuilt package; it is not a
  reconstructed CATProduct occurrence tree or a placement-fidelity claim.
- Undecodable transforms are classified as such and unresolved parts are
  preserved in the instance tree. Against the submarine STEP oracle no rotated
  instance is shown as `identity` (fixed 2026-11-29: refuted identities 3 → 0).
  Cost: 20 instances of `MD-MTU-16V-652-MB81` moved from `identity` to
  `undecodable`, 17 of them siblings whose STEP placement is identity but not
  derivable from the bytes
  ([W9 correction](evidence/2026-11-22-w9-step-assemblies.md)).
- **Parity detail.** On the full corpus (2026-11-29, `93760ce`), Python ≡
  native Rust covers the summary (parsed-equal), the PLY (byte-identical) and
  error classes; Python ≡ WASM covers the summary including the `quality`
  block, f32 vertex and u32 triangle buffers, and per-triangle native colors
  on the 80 parts that carry them. The first pass found 6 summary-only
  divergences, fixed before the second.



## Known gaps in detail

These are documented negatives, each recorded in a committed artifact. The
terminal-scope statement is [ADR-0004](adr/0004-terminal-state-web-viewer.md).

- **Exact geometry or manufacturing (B-rep, STEP AP203/AP214 solids).** The
  default output is triangles. Exact STEP is opt-in research: the Phase 7
  close measured 0/1,442 exact solids, dyn-125 later 530/1,381 (38.38%),
  N-401 609/1,381 (44.10%), dyn-890 739/1,381 (53.51%), dyn-930 886/1,381 (64.16%), dyn-936 938/1,381
  (67.92%), dyn-938 962/1,381 (69.66%), dyn-939 1,028/1,381 (74.44%) and dyn-980 1,151/1,381 (83.35%) under the current Rule 1 contract. The shipped STEP
  surface is faceted (53/1,442) and carries no product structure
  ([progress](exact-step-progress.md), [ROADMAP](ROADMAP.md),
  [v1.0 release notes](releases/v1.0.md)).
- **Metrology and tolerances.** An L2 pass certifies a non-empty manifold
  mesh, never surface completeness or distance to the real geometry.
  47 passing Dev parts declined geometry and 740 depend on the `dup-pin`
  inference; only two parts have a valid external reference. Always read the
  export summary's `quality` block and warnings.
- **Files whose payload holds no meshable content.** Phase 4 byte-closed the
  failure families: 128 no-pool stores carry zero facet records, 125
  missing-locator headers are unreachable by construction, and the UV family's
  element coordinates are not in the payload. No decode rule can export
  geometry the payload does not hold ([ROADMAP](ROADMAP.md),
  [v1.0 release notes](releases/v1.0.md)).
- **Reading the L3 headline as decoded geometry.** 23/23 is construct
  coverage (21 decoded, 2 documented-negative, 0 documented-open), not "all
  decoded". No aggregate corpus rate exists for L3, and the L3 quadrics are fitted to CATIA's stored triangles
  rather than read as exact B-rep records
  ([L3 claims](evidence/data/br6-l3-claims.csv),
  [vocabulary provenance](agents/br6-vocabulary-provenance.md)).
- **CATIA V5 R18, pre-R15 or R25+ files.** R18 passes 48.3%; files with no
  version marker (154 of 240 carry only V5R8–R14 tokens) pass 87.1%; R25–R32
  have 5 parts in Dev and the no-marker band is 0/7 in held-out v2; R33–R35
  are untested because no candidate source was found
  ([held-out v2](design/heldout-v2.md)).
- **Geometry from a `.CATProduct` itself.** Products carry no geometry store
  (census 0/382); the assembly viewer resolves structure, placement and
  transforms, not product geometry.
- **Instance placements the binary cannot attribute.** They are classified
  `undecodable` and shown without a placement, never masked as identity
  ([W9 oracle](evidence/2026-11-22-w9-step-assemblies.md)).
- **As a converter of record.** For most parts there is no ground truth; the
  viewer is a partial decode inspector, not a CAD viewer. The figures above
  are sanity rates, not accuracy.
