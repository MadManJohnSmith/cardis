# catpart-parser

An open-source parser for Dassault Systèmes **CATIA V5** part and product
files (`.CATPart`, `.CATProduct`) — reading the binary format directly,
**without a CATIA installation**.

[![CI](https://github.com/MadManJohnSmith/catpart-parser/actions/workflows/ci.yml/badge.svg)](https://github.com/MadManJohnSmith/catpart-parser/actions/workflows/ci.yml)
[![L1 clean-parse (Dev)](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/MadManJohnSmith/catpart-parser/gh-pages/fitness-latest.json)](https://github.com/MadManJohnSmith/catpart-parser/blob/main/fitness/history.jsonl)

**Try it live** — runs entirely in your browser (WebAssembly; files never
leave the machine): drag a `.CATPart` — or a `.CATProduct` with its parts
folder / `.zip` — onto the
[viewer](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html).
To open the hosted TR-1700 S42 mesh preview directly, use
[View the S42 submarine](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html?flatAssembly=assets/s42/assembly.json).
More decoded-output examples in the
[export gallery](https://madmanjohnsmith.github.io/catpart-parser/gallery.html).

![The TR-1700 S42 submarine mesh view in the browser, rendered from 756
reachable unique CATPart files in the local snapshot; the camera makes a
short side-to-side orbit](docs/readme-assets/viewer-demo.gif)

The L1 badge is the fitness headline (one headline per level, ADR-0001),
read from the `gh-pages` endpoint and refreshed locally by
`scripts/publish_fitness.py` — never in CI (ADR-0003). The accepted-run
series for L1 and L2 lives in `fitness/history.jsonl` (append-only) and
`fitness-history.json`.

## Why

CATIA V5 stores models in a proprietary, undocumented binary format. Today the
only ways to read these files are:

- Commercial converters (paid, closed source).
- COM automation of a running CATIA instance (requires a paid license).

There is no free, open-source binary parser. This project aims to be the
first complete one, enabling interoperability, archival access, and tooling
for everyone who receives CATIA files without owning a CATIA seat.

## What works today

| Capability | Result | Evidence |
|---|---|---|
| **L1 — metadata & containers** (`catpart-inspect`) | 99.66% Dev (1,745/1,751), 100% held-out (73/73) — Phase 3 closed 2026-11-08 | [ROADMAP](docs/ROADMAP.md), [format docs](docs/format/README.md) |
| **L2 — mesh export** (`catpart-export` → binary PLY) | **92.69% Dev (1,280/1,381)** produce a **non-empty manifold mesh**; held-out **61/61 (100%)** across one repository (`Guilherme115/Motor-V6`, R20/R21 only, 61 of 1,442 parts = 4.2%). Accepted run `20261212T020324Z-9a461f` (2026-12-12): +31 Dev and +4 held-out passes, 0 regressions vs. the 2026-11-29 baseline. Phase 4 closed 2026-11-13 at the re-adjusted bar of 74.80% (original bar 80%). **L2 is a sanity gate, not geometric fidelity** — see the breakdown below. | [run evidence](docs/evidence/2026-12-11-l2-full-xyz-run.md), [close-out](docs/evidence/2026-11-13-phase4-close.md), [honesty audit](docs/evidence/audit-honesty.md) |
| **Part viewer** (WASM, in the browser) | Full-corpus parity on the current decoder (2026-11-29, `93760ce`): Python ≡ native Rust **3,266/3,266** (summary parsed-equal, PLY byte-identical, error classes); Python ≡ the shipped WASM bundle **1,442/1,442** parts (summary incl. the `quality` block, f32 vertex and u32 triangle buffers, and per-triangle native colors on the 80 parts that carry them). The first pass found 6 summary-only divergences (a split-skip counter and two WASM serialization gaps), fixed before the second. | [Phase 3 parity](docs/evidence/2026-11-29-phase3-dup-pin-ablation.md#3-parity-on-the-full-corpus-agentvm2) |
| **Assembly viewer** (`.CATProduct`, multi-file) | Folder/`.zip` drag-drop ingestion, decoded `[tx, ty, tz, qw, qx, qy, qz]` transforms (f64le, w-first quaternion), GPU-instanced rendering, exploded view, 4-state classification tree; P4 Assembly Bar met on the 2026-11-16 acceptance set. **TR-1700 S42 mesh preview:** use the direct Main-page link or open the web viewer and click **Open S42 submarine mesh preview**; the browser downloads the prebuilt mesh package from the site. Users with their own snapshot can instead choose its `Submarine-Tr-1700-S42-Catia` folder. It shows 756 reachable unique part meshes; it is not a reconstructed CATProduct occurrence tree or a placement-fidelity claim. **Fixed 2026-11-29:** the 3 instances the submarine STEP oracle rotates (`MD-escape-mtu-B2YR`, `MD-base-motor-01` ×2) were shown as `identity`; a rotation-bearing shared body that cannot be attributed now decodes `undecodable` (STEP-refuted identities 3 → 0; 17 sibling instances in the same documents also become `undecodable`, because their identity was not derivable from the bytes). | [viewer](site/viewer/viewer.html), [spec](docs/specs/phase6-assembly-viewer-spec.md), [bar](docs/evidence/2026-11-14-p4-assembly-bar.md), [W9 oracle](docs/evidence/2026-11-22-w9-step-assemblies.md) |
| **L3 — B-rep constructs** | Phase 7 closed 2026-11-18 with 23/23 construct classes resolved (14 decoded · 3 negative · 6 open). Its **0/1,442 exact STEP** figure is a dated close-out baseline, not a current corpus result. | [close-out](docs/evidence/2026-11-18-phase7-close.md), [current exact STEP progress](docs/exact-step-progress.md) |
| **STEP export** | `catpart-export` writes a binary PLY mesh and prints a JSON summary; faceted STEP is produced by a separate workflow. Exact B-rep STEP generation is under opt-in research; the N-401 run measured **609/1,381 (44.10%)** (2026-12-13) under the same metric; dyn-125 had measured 530/1,381 (38.38%) on 2026-12-09. | [exact STEP progress](docs/exact-step-progress.md) |

### Exact STEP work — current status (Dev run 2026-12-09 · TR-1700 re-eval 2026-12-07)

The project is measuring whether decoded CATIA geometry can produce exact,
OCCT-valid STEP solids. This work is separate from the shipped faceted mesh
export. Keep the three scoreboards distinct and never combine them:

| Measure | Latest measured result | What it means |
|---|---|---|
| Whole Dev corpus (1,381 parts) | **609 exact of 1,381 (44.10%)**, measured 2026-12-13 (N-401) under the current Rule 1 contract: 79 parts gained and none lost against dyn-125, which measured 530/1,381 (38.38%) on 2026-12-09. Historical wave 5 was 502 (36.35%) under the earlier contract. | Current exact-solid score with the applied Rule 3 volume tolerance persisted per row. That tolerance is per-part (max 8.617412), so 389 exact rows have a relative volume error above 1e-4 and 45 exact rows carry an applied tolerance above 0.1: a pass is not tight volume agreement ([N-401 note](docs/evidence/2026-12-13-n401-dev-rerun.md), [parts CSV](docs/evidence/data/n401-dev-parts.csv); earlier [dyn-125 note](docs/evidence/2026-12-09-dyn-125-current-rule1-dev.md), [parts CSV](docs/evidence/data/dyn-125-dev-parts.csv)). The wave-5 comparison is observational, not causal. CATIA face fidelity is a separate track. |
| Opt-in record-set probe | Historical bounded probe: the dyn-81 run recorded **92/92 candidates + 2 controls** passing Rules 1–3; 984 emitted faces across 94 rows ([note](docs/evidence/2026-12-08-dyn-81-record-set-exact.md), [summary CSV](docs/evidence/data/dyn81-record-set-exact-summary.csv)). | Not a corpus figure: these are 94 record-set rows, not 94 corpus parts or proof that record sets are CATIA bodies. It predates the corrected Rule 1; its surfaces and names remain eligible, and a rerun has not been made. |
| TR-1700 / Issue #83 | **Latest committed verdict (wave-6 re-eval, dyn-51, 2026-12-07): 0/9 STEP files** exceeded 50% matched oracle faces (strict and half-cylinder metrics). Half-cylinder matched **14,098/442,668 faces (3.18%)**. Target: at least 5/9 ([wave-6 note](docs/evidence/2026-12-07-issue83-wave6-reeval.md), [summary CSV](docs/evidence/data/issue83-wave6-summary.csv)). | The verdict predates the Rule 1 correction; a rerun under the current contract is still pending. Separate CATIA-fidelity goal; exact-solid validity does not imply oracle-face matching. |

Recent changes merged to `main`: mixed compact see-body decoder recovery (#185),
the opt-in record-set exact-STEP probe (#187), restoration of the preregistered
Rule 1 contract (#189), and signed mesh-volume handling (#188). The N-401
whole-Dev run (2026-12-13) is the current Rule 1 result (609/1,381); it replaced
the dyn-125 result (530/1,381) and the later estimates, and its preflight and
artifact checks passed. The TR-1700 face-fidelity track was re-evaluated in
wave-6 (dyn-51, 0/9 STEP files over 50%), so a rerun under the current contract
remains pending. The evidence, definitions, and next steps live in the
[exact STEP progress page](docs/exact-step-progress.md).

> **L3 quadrics are recognized from the tessellation, not read as exact
> B-rep records.** The cylinders, cones and spheres counted as "decoded"
> are fitted to CATIA's stored triangles; that construct-coverage result
> does not establish exact solids. The Phase 7 close-out measured 0/1,442
> exact STEP solids on 2026-11-18; the dyn-125 run later measured
> 530/1,381 (38.38%) and the N-401 run 609/1,381 (44.10%)
> ([progress](docs/exact-step-progress.md)).

### What an L2 pass means — quality breakdown (Dev, 1,381 parts)

In the current tree every L2 failure is a part with **no mesh at all**:
the exporter itself refuses any record that would break the manifold
check and filters degenerate members, so the manifold and degenerate
checks never fail. An L2 pass therefore means "the part produced a
non-empty mesh"; it does not measure completeness or distance to the
real geometry. Exclusive classes (each part counted once). L2 status and the
quality categories below come from accepted run `20261212T020324Z-9a461f`.
Loss and inference
come from the export summary's `quality` block on the same `src/`, the same
definition the viewer's badge uses:

| Class | Parts | Share |
|---|---:|---:|
| Pass, `quality` complete: nothing declined, nothing inferred | 515 | 37.3% |
| Pass, declined geometry only | 25 | 1.8% |
| Pass, `dup-pin` inferred welds only | 680 | 49.2% |
| Pass, declined geometry **and** `dup-pin` welds | 60 | 4.3% |
| Fail — no mesh (`empty-mesh` 72, `missing-geometry-store` 19, `empty-geometry-store` 10) | 101 | 7.3% |
| **Total** | **1,381** | 100% |

Overlapping views of the same rows: 85 passing parts declined geometry
(25 + 60) and 740 depend on the `dup-pin` inference (680 + 60).

**Two counts, two definitions.** The 85 are parts whose `quality` block
names any declined unit. That includes curve-entry loops with no
coordinates and refused route records, which have no measurable area.
The `F_int` area tally below is from the 2026-11-29 audit run and is not
recomputed by the current fitness report. The honesty audit's earlier
"121" used a different set of warning classes: it counted
`unused-pool-vertices` and degenerate `members-filtered` warnings, which
lose no surface, and left out refused route records. It is superseded by
the current 85-part count. `dup-pin` welds a curve-entry skip slot to the preceding
written vertex; its own evidence rates it 95.6% on the loops that can be
checked, and 90.4% of the welded loops cannot be checked
([curve-entry analysis](docs/evidence/2026-11-12-curve-entry-analysis.md)).

Only two external references are the same tessellation as their part
(Audi R8, Ducati Motor). On the current decoder both are complete to within
1 mm: **net missing area 0.02% (Audi) and 0.00% (Ducati)**. These figures
hold **only for those two parts**, not for the rest of the corpus, where
85 passing Dev parts declined geometry and the 82 W26/W28 see-body parts
(one repository) have no oracle at all. On the two oracles, surface distance
ours→ref is p95 0.00026 / max 0.00099 mm (Audi) and p95 0.000035 / max
0.00081 mm (Ducati). Ref→ours max is 18.5 mm on Audi, at the 15 reference
triangles the export lacks. With `dup-pin` disabled they would miss **21.54%
and 6.56%**. Every triangle the weld adds is an exact reference triangle
(57,498/57,498 and 22,367/22,367; the earlier "73–77%" was W12's 1 µm
rounding key, see [Phase 4](docs/evidence/2026-11-29-phase4-fidelity-and-laws.md)). Corpus-wide, the weld moves L2 by one part (1,247 → 1,246, measured before W28)
but carries 28.2% of the triangles of the dev parts that use it and 625 of
their closed shells ([Phase 3 ablation](docs/evidence/2026-11-29-phase3-dup-pin-ablation.md); the 12–17% missing figures
published earlier were measured on the 2026-11-22 tree, before the 4-bit law
and W26).

Declined geometry is measured in mm² as `F_int`, an upper bound on missing
area: 53 of 1,352 exporting Dev parts decline any. It is published as a
distribution, because its tail holds misread records the guard was right to
refuse. Which decoding rules count as `law` (≥ 5 adopting parts from ≥ 2
repositories) and which as `candidate` is recorded per rule, with the measured
adopters. Dodge Challenger is an `invalid-oracle` and is not scored. A
held-out v2 drawn only from never-seen repositories is proposed separately
([Phase 4](docs/evidence/2026-11-29-phase4-fidelity-and-laws.md),
[held-out v2](docs/design/heldout-v2.md)).

### L2 by CATIA version and quality (Dev)

| Version | Parts | Pass | Pass % | Clean | Declined only | `dup-pin` only | Declined + `dup-pin` | No mesh |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| R19–R21 | 948 | 932 | 98.3% | 238 | 3 | 631 | 60 | 16 |
| R15–R18 | 158 | 127 | 80.4% | 101 | 0 | 26 | 0 | 31 |
| No CNEXTINFOS marker (154 carry pre-R15 V5R8–R14 tokens) | 240 | 188 | 78.3% | 151 | 22 | 15 | 0 | 52 |
| R23–R24 | 30 | 28 | 93.3% | 22 | 0 | 6 | 0 | 2 |
| R25+ (R25, R26, R28, R32) | 5 | 5 | 100% | 3 | 0 | 2 | 0 | 0 |
| **All** | **1,381** | **1,280** | **92.69%** | **515** | **25** | **680** | **60** | **101** |

**Version blind spot:** modern releases are barely represented — R25–R32
total **5 parts (6 files) in Dev and none in held-out**, and there is **no
coverage of R33–R35** (V5-6R2023 and later). Within R15–R18, R18 alone
passes 14/29 (48.3%).

### Two baselines, never mixed

| Baseline | Population | L1 | L2 | Run |
|---|---|---:|---:|---|
| **A, legacy** | Dev 1,381 parts; held-out 61 parts, one repository (Motor-V6, R20/R21) | Dev 1,745/1,751; held-out 73/73 | Dev **1,249/1,381 (90.44%)**; held-out **57/61 (93.44%)** | `20261129T192008Z-6b280b` |
| **B, held-out v2** | 319 never-seen parts, 26 owners, frozen 2026-11-29; 72 of them R25–R32 | 319/319 (by construction: the census excluded the 3 of 783 candidates that failed L1, a census L1 rate of 780/783 = 99.62%) | **292/319 (91.54%)** | `20261129T180334Z-7897bb` (once, read-only) |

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
`missing-geometry-store` and **2 `not-manifold`**. That last class appears
in no baseline A row. Of B's 292 passes, `quality` is `complete` on 103,
`inferred` on 166, `partial+inferred` on 20 and `partial` on 3. Baseline B
was measured once and no code or rule was changed from its results. R33–R35
remain untested: no source was found
([held-out v2](docs/design/heldout-v2.md)). Held-out v2 files, like the corpus, are
used locally only. The repository and the public site carry their metadata
(sha256, source URL, license) and none of their bytes.

Notes:

- The L2 population is parts-only: sampled products carry no geometry
  stores (0/37 — documented negative,
  [docs/evidence/2026-11-08-geometry-payloads.md](docs/evidence/2026-11-08-geometry-payloads.md)).
- Of the 101 failing Dev parts, 48 are documented negatives: 44 hold only
  unbounded reference planes (no surface to mesh) and 4 are non-CATPart
  stubs. The honest Dev ceiling under the current definition is therefore
  1,333/1,381 = 96.52% — a measured ceiling, not a result, and the
  denominator is not redefined
  ([dyn-129 census](docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md),
  [reference-plane negative](docs/evidence/2026-11-29-reference-plane-only.md)).
- Undecodable transforms are classified as such and unresolved parts are
  preserved in the instance tree; against the submarine STEP oracle no
  rotated instance is shown as `identity` (fixed 2026-11-29: refuted
  identities 3 → 0). Cost: 20 instances of `MD-MTU-16V-652-MB81` moved
  from `identity` to `undecodable`, 17 of them siblings whose STEP
  placement is identity but not derivable from the bytes
  ([W9 correction](docs/evidence/2026-11-22-w9-step-assemblies.md)).
- The part viewer shows a visible badge when an export is partial
  (declined records) or inferred (`dup-pin` welds, inferred grid
  connectivity, untrimmed B-spline surfaces), from the summary's
  `quality` block.

## When NOT to use this

Every claim below is a documented negative recorded in a committed
artifact, cited as path:line. The terminal-scope statement is
[ADR-0004](docs/adr/0004-terminal-state-web-viewer.md).

- **Exact geometry / manufacturing (B-rep, STEP AP203/AP214 solids):** the
  default output is triangles. The Phase 7 close-out measured 0/1,442 exact
  STEP solids; the later dyn-125 run measured 530/1,381 (38.38%) and the
  N-401 run 609/1,381 (44.10%) under the current Rule 1 contract ([progress](docs/exact-step-progress.md)). At the
  Phase 7 close,
  0/76 closed shells satisfied the loop-segment B-rep pairing law and the
  exporter refused rather than inventing topology
  ([docs/ROADMAP.md:288-294](docs/ROADMAP.md), [exact STEP status](docs/exact-step-progress.md)). The shipped STEP surface
  is faceted (53/1,442) and carries no product structure
  ([docs/releases/v1.0.md:239-247](docs/releases/v1.0.md)).
- **Metrology and tolerances:** an L2 pass certifies topology legality —
  a non-empty manifold mesh — never surface completeness or distance to
  the real geometry
  ([docs/releases/v1.0.md:182-186](docs/releases/v1.0.md)). 85 passing Dev
  parts declined geometry and 740 depend on the `dup-pin` inference
  ([README.md:97-98](README.md#L97-L98)); only two parts have a valid
  external reference and those figures hold only for them
  ([README.md:113-124](README.md#L113-L124)). Always read the
  export summary's `quality` block and warnings.
- **Files whose payload holds no meshable content:** the Phase-4 close
  byte-closed the failure families — 128 no-pool stores carry zero facet
  records (structurally incapable of an export), 125 missing-locator
  headers are unreachable by construction, the UV family's element
  coordinates are not in the payload — and the bar re-adjusted to the
  measured ceiling, margin 0 ([docs/ROADMAP.md:133-141](docs/ROADMAP.md);
  the ceiling is measured, not unfinished,
  [docs/releases/v1.0.md:129-142](docs/releases/v1.0.md)). These absences
  are in the bytes; no decode rule can export geometry the payload does
  not hold.
- **Reading the L3 headline as decoded geometry:** 23/23 is construct
  coverage — 14 decoded + 3 documented-negative + 6 documented-open,
  candidate 0 — and publishing it as "all decoded" would be false
  ([docs/evidence/data/br6-l3-claims.csv:3-7](docs/evidence/data/br6-l3-claims.csv),
  [docs/releases/v1.0.md:76-80](docs/releases/v1.0.md)). No aggregate
  corpus rate exists for L3: the 0.6530 context rate is "reported
  alongside the headline, never gating"
  ([docs/evidence/data/br6-l3-claims.csv:17](docs/evidence/data/br6-l3-claims.csv)),
  and the frozen counts of the eight unprovenanced denominator cells are
  not decode rates
  ([docs/agents/br6-vocabulary-provenance.md:52](docs/agents/br6-vocabulary-provenance.md),
  [docs/releases/v1.0.md:219-233](docs/releases/v1.0.md)). The six opens'
  published ceilings are bounds, not decode rates
  ([docs/releases/v1.0.md:158-178](docs/releases/v1.0.md)). The earlier
  4,289-loop SRF-05 "ceiling" is withdrawn and must not be cited
  ([docs/ROADMAP.md:287](docs/ROADMAP.md)).
- **CATIA V5 R18, pre-R15 or R25+ files:** R18 passes 48.3%; files with no
  version marker (154 of 240 carry only V5R8–R14 tokens) pass 78.3%;
  R25–R32 have 5 parts in Dev and the no-marker band is 0/7 in held-out
  v2; R33–R35 are untested — no candidate source was found
  (L2-by-version table, blind spot and baseline-B bands above,
  [README.md:140-154](README.md#L140-L154);
  [docs/design/heldout-v2.md:65-67](docs/design/heldout-v2.md)).
- **Extracting geometry from a `.CATProduct` itself:** products carry no
  geometry store — census 0/382, 0/374 name-table hierarchy — and the
  assembly viewer resolves structure, instance placement and transforms,
  not product geometry ([docs/ROADMAP.md:236](docs/ROADMAP.md),
  [docs/releases/v1.0.md:124-127](docs/releases/v1.0.md)).
- **Assemblies whose instance placements the binary cannot attribute:**
  such instances are classified `undecodable` and shown without a
  placement — no identity-fallback masking
  ([docs/ROADMAP.md:238](docs/ROADMAP.md);
  [docs/evidence/2026-11-22-w9-step-assemblies.md:70](docs/evidence/2026-11-22-w9-step-assemblies.md)).
- **As a converter of record:** for most parts there is no ground truth;
  the viewer is a partial decode inspector, not a CAD viewer
  ([docs/releases/v1.0.md:211-215](docs/releases/v1.0.md)). The figures
  above are sanity rates, not accuracy.

## Project status (ADR-0004, amended 2026-11-29)

**Active.** The phased plan closed at `v1.0` (2026-11-18) and those
phases stay closed; the decoder and the browser viewer remain under
active maintenance. Reported figures carry their run date and tree.
Feature-tree recovery, editable parameters and exact B-rep are out of
scope ([ADR-0004](docs/adr/0004-terminal-state-web-viewer.md)).

## Quick start

Requires Python ≥ 3.11. No CATIA installation, no license needed.

```console
$ pip install .

$ catpart-inspect model.CATPart      # schema-v1 JSON: header, container
                                     # inventory, document_name, trailer
$ catpart-export model.CATPart -o mesh.ply
                                     # geometry export (binary PLY); classified
                                     # failures exit 1 with an error_class JSON
                                     # on stderr
$ catpart-diff A.CATPart B.CATPart --json
                                     # version-diff-v1 JSON; --sections adds
                                     # container changes and mesh distance
$ catpart-fitness                    # corpus fitness protocol (ADR-0001);
                                     # run from the repository root
```

Browser option (no install): the
[viewer](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html)
at the top of this page — orbit/zoom, wireframe/solid, metadata panel,
curve overlay, in-browser sanity gate, exploded assembly view.

## Documentation

| Doc | Contents |
|---|---|
| [docs/format/README.md](docs/format/README.md) | The reverse-engineered `.CATPart`/`.CATProduct` format documentation |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Phase-by-phase plan and status blocks |
| [docs/adr/](docs/adr/) | ADRs: 0001 fitness protocol · 0002 Python-first parser · 0003 local fitness runs + gh-pages publication · 0004 web viewer and closure at v1.0 (amended 2026-11-29: active maintenance) |
| [docs/specs/](docs/specs/) | Design authorities per phase (viewer, assembly viewer) |
| [docs/evidence/](docs/evidence/) | Dated evidence notes + claims CSVs behind every headline number |
| [docs/corpus-report.md](docs/corpus-report.md) | The public corpus: composition and triage summary |
| [docs/research/format-landscape.md](docs/research/format-landscape.md) | Survey of existing CATIA readers (the "Why" context, in depth) |

## Roadmap

| Level / Phase | Deliverable | Status |
|---|---|---|
| L0 | Public corpus + byte-level triage with reproducible evidence | done (Phase 0/1) |
| L1 | Container/section map, metadata, container inventory, names | done (Phase 3) |
| L2 | Geometry basics: renderable meshes; **faceted STEP (triangle mesh, not exact B-rep)** | closed 2026-11-13 at the re-adjusted bar of 74.80% (original bar 80%); current rate 92.69% (run 20261212T020324Z-9a461f; 1,280/1,381 Dev, 61/61 held-out) |
| Phase 5 (Viewer: Parts) | Client-side .CATPart parsing in WebAssembly, 3D WebGL render | done (Phase 5) |
| Phase 6 (Assemblies) | Client-side .CATProduct parsing, multi-part instancing, 3D placement | done (Phase 6) |
| L3 | B-rep constructs: topology graph + **faceted STEP (not exact B-rep)** | Phase 7 construct coverage closed 2026-11-18 — 14 decoded · 3 negative · 6 open. Its dated 0/1,442 exact STEP baseline is historical; dyn-125 later measured 530/1,381 and N-401 609/1,381, with the applied Rule 3 tolerance persisted per row. |

## Progress

Spec-by-spec summary — authoritative per-ticket state lives in the
[issue tracker](https://github.com/MadManJohnSmith/catpart-parser/issues).

| Spec | Scope | State |
|---|---|---|
| A — tooling & CI ([#8](https://github.com/MadManJohnSmith/catpart-parser/issues/8)) | package skeleton, CLI, fixture generator, fitness runner, GitHub Actions, gh-pages | 6/6 done (2026-11-09) |
| B — format inference ([#9](https://github.com/MadManJohnSmith/catpart-parser/issues/9)) | container table & trailer, header/tail semantics, payload blocks, CGMGeom/CATCGRCont, R19 vs R21, format doc v1 | 6/6 done (2026-11-09) |
| C — L1 parser ([#10](https://github.com/MadManJohnSmith/catpart-parser/issues/10)) | schema v1 + baseline, feature tree, names/units, acceptance, publication | 5/5 done (Phase 3, 2026-11-08) |
| D — L2 geometry ([#28](https://github.com/MadManJohnSmith/catpart-parser/issues/28)) | store navigation, vertex pool, primitive semantics, export CLI, L2 fitness, grind to bar | 6/6 done (Phase 4, 2026-11-13; now 92.69% after the full-XYZ see-body fallback, plus the post-v1.0 fixes, the 4-bit facet law, W26 and W28) |
| E — WASM viewer ([#39](https://github.com/MadManJohnSmith/catpart-parser/issues/39)) | Rust toolchain, L1/L2 port + fidelity harness, composite decode, WASM boundary + viewer shell, in-browser reproduction, publication | 7/7 done (Phase 5, 2026-11-14) |
| F — assemblies ([#45](https://github.com/MadManJohnSmith/catpart-parser/issues/45)) | product census, pairing law, transforms & instance binding, WASM product core, multi-file ingestion, 3D placement, UI + classification tree, headless Playwright acceptance | 12/12 done (Phase 6, 2026-11-16) |
| G — B-rep ([#47](https://github.com/MadManJohnSmith/catpart-parser/issues/47)) | B-rep construct vocabulary, per-construct decode, topology graph + faceted STEP, L3 close | 6/6 done (Phase 7, 2026-11-18) |

## Architecture

Two implementations kept in lockstep by the fidelity harness (last full-corpus run on the 2026-11-29 tree; see *What works today*): the Python
reference (`src/catpart/`) and the Rust→WASM port (`port/`) that powers the
browser viewer. The assembly pipeline:

```mermaid
flowchart TD
    subgraph Ingestion["1. Multi-File Ingestion (Browser)"]
        ZIP[".zip archive"] --> CAT["Virtual File Catalog"]
        DIR["Folder drop"] --> CAT
        FILES[".CATProduct + .CATParts"] --> CAT
    end

    subgraph RustWasm["2. Rust WASM Pipeline (port/src/product)"]
        PROD[".CATProduct binary"] --> FRAME["Framing & Pool Scanner\n(fe 7c 02 scanner)"]
        FRAME --> PAIR["Pairing Engine\n(PartNumber, InstanceName)"]
        PROD --> TRANS["Transform Decoders\n(129B / 81B / R15 records)"]
        TRANS --> BIND["Binding Engine\n(sequential 1:1 / proxy)"]
        PAIR --> WASM["WASM Boundary\n(decode_product_structure)"]
        BIND --> WASM
    end

    subgraph ViewerScene["3. In-Browser 3D Scene Graph (Three.js)"]
        CAT --> STEM["Case-Normalized Stem Matcher"]
        WASM --> STEM
        STEM --> CACHE["Geometry Cache\n(Unique Part Allocation)"]
        CACHE --> INST["3D Instancing Nodes\n(Shared GPU Buffers)"]
        INST --> EXP["Exploded View Transform"]
        EXP --> CANVAS["WebGL Canvas Scene"]
    end

    subgraph Classification["4. UI Tree & Anti-Masking Invariant"]
        STEM --> CLAS{"Instance Status"}
        CLAS -->|Uploaded + Decoded Transform| PLACED["Placed (Spatial T)"]
        CLAS -->|Uploaded + No _Position| IDENT["Identity (Origin Default)"]
        CLAS -->|Part Not Uploaded| UNRES["Unresolved Part (Preserved in Tree)"]
        CLAS -->|Undecodable Transform| UNDEC["Undecodable (Classified, NOT Origin)"]
        PLACED --> TREE["Assembly Tree & 4-State Tallies"]
        IDENT --> TREE
        UNRES --> TREE
        UNDEC --> TREE
    end
```

## Development

Repository layout:

| Path | Contents |
|---|---|
| `src/catpart/` | Python reference implementation (`catpart-inspect` / `-export` / `-fitness`) |
| `port/` | Rust → WASM port powering the browser viewer (toolchain pinned in `port/rust-toolchain.toml`) |
| `docs/` | format docs, ROADMAP, ADRs, specs, evidence |
| `fitness/` | `history.jsonl` + per-run reports (append-only) |
| `manifests/` | corpus manifest CSV |
| `scripts/` | triage scripts, fitness publication, acceptance runners |
| `viewer/` | browser viewer sources — published from the `gh-pages` branch |

Local setup and merge gate (mirrors CI):

```console
$ python -m venv .venv && .venv/bin/pip install -e '.[test,lint]'
$ scripts/check.sh    # pinned ruff + pytest + the port/ cargo suite
```

The corpus is never committed, downloaded or cached — CI runs fixture-free
(ADR-0003); real fitness runs happen locally on the machine holding
`corpus/` and publish to `gh-pages`.

## Method

- **Corpus-driven.** Fitness is the share of the corpus that parses
  cleanly (L1), plus the L2 geometry-sanity share of parts whose export
  is sane (non-empty manifold mesh, finite bounding box;
  closed-volume-where-expected is reported as a component, not gated).
  L2 is a sanity gate, not a fidelity measure: in the current tree its
  only failing check is "no mesh".
- **Evidence-driven.** Every structural claim is tied to concrete byte ranges
  and file digests; negative findings are recorded too.
- **Interop-only reverse engineering.** We document observed structures; no
  proprietary code is redistributed. See *Legal* below.

## Legal

Reverse engineering a file format for interoperability. This project
redistributes no Dassault code and does not use leaked specifications. The
format documentation produced here is derived from observing real files and
documented tool behavior.

## License

[Apache-2.0](LICENSE) — chosen for its explicit patent grant.
