<div align="center">

# catpart-parser

**Read CATIA V5 `.CATPart` and `.CATProduct` files without CATIA.**

An open-source parser for Dassault Systèmes' proprietary CATIA V5 binary
format, built by evidence-driven reverse engineering: a Python reference
implementation plus a Rust → WebAssembly port that runs in your browser.

[![CI](https://github.com/MadManJohnSmith/catpart-parser/actions/workflows/ci.yml/badge.svg)](https://github.com/MadManJohnSmith/catpart-parser/actions/workflows/ci.yml)
[![L1 clean-parse (Dev)](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/MadManJohnSmith/catpart-parser/gh-pages/fitness-latest.json)](https://github.com/MadManJohnSmith/catpart-parser/blob/main/fitness/history.jsonl)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python ≥ 3.11](https://img.shields.io/badge/python-%E2%89%A53.11-blue.svg)](pyproject.toml)

[**Open the viewer**](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html) ·
[S42 submarine demo](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html?flatAssembly=assets/s42/assembly.json) ·
[Export gallery](https://madmanjohnsmith.github.io/catpart-parser/gallery.html) ·
[Project site](https://madmanjohnsmith.github.io/catpart-parser/) ·
[Format docs](docs/format/README.md) ·
[Español](README.es.md)

</div>

![The TR-1700 S42 submarine mesh view in the browser, rendered from 756
reachable unique CATPart files in the local snapshot; the camera makes a
short side-to-side orbit](docs/readme-assets/viewer-demo.gif)

<sub>The TR-1700 S42 submarine in the browser viewer: 756 reachable unique
part meshes decoded client-side. Files never leave your machine. The L1 badge
is the fitness headline (one headline per level, ADR-0001), read from the
`gh-pages` endpoint and refreshed locally by `scripts/publish_fitness.py`,
never in CI (ADR-0003). The accepted-run series for L1 and L2 lives in
`fitness/history.jsonl` (append-only) and `fitness-history.json`.</sub>

## Why

CATIA V5 stores models in a proprietary, undocumented binary format. Today the
only ways to read these files are commercial converters (paid, closed source)
or COM automation of a running CATIA instance (requires a paid license).

There is no free, open-source binary parser. This project aims to be the
first complete one, enabling interoperability, archival access and tooling
for everyone who receives CATIA files without owning a CATIA seat.

## Results at a glance

Every figure is measured on a public corpus, carries its run date, and links
to the committed evidence behind it.

| Capability | Result | Measured | Evidence |
|---|---|---|---|
| **L1** metadata and containers (`catpart-inspect`) | **1,745/1,751** Dev files (99.66%) · held-out **73/73** | run `20261212T020324Z-9a461f`, 2026-12-12 | [format docs](docs/format/README.md) |
| **L2** mesh export (`catpart-export`, binary PLY) | **1,280/1,381** Dev parts (92.69%) · held-out **61/61** | run `20261212T020324Z-9a461f`, 2026-12-12 | [run note](docs/evidence/2026-12-11-l2-full-xyz-run.md) |
| **L2** on never-seen parts (held-out v2, 26 owners) | **292/319 (91.54%)** | run `20261129T180334Z-7897bb`, 2026-11-29 | [held-out v2](docs/design/heldout-v2.md) |
| **Python ≡ Rust ≡ WASM** parity | native Rust **3,266/3,266**, browser WASM **1,442/1,442** parts | `93760ce`, 2026-11-29 | [parity](docs/evidence/2026-11-29-phase3-dup-pin-ablation.md#3-parity-on-the-full-corpus-agentvm2) |
| **L3** B-rep construct coverage | **23/23** classes resolved: 14 decoded · 3 negative · 6 open | Phase 7 close, 2026-11-18 | [close-out](docs/evidence/2026-11-18-phase7-close.md) |
| **Exact STEP solids** (research, opt-in) | **609/1,381** Dev parts (44.10%) | N-401, 2026-12-13 | [progress](docs/exact-step-progress.md) |
| **CATIA face fidelity** on TR-1700 (Issue #83) | **0/9** STEP files above 50% matched faces (target 5/9) | wave-6 re-eval, 2026-12-07 | [note](docs/evidence/2026-12-07-issue83-wave6-reeval.md) |

**How to read these numbers**

- **L2 is a sanity gate, not geometric fidelity.** A pass means the part
  produced a non-empty manifold mesh. 85 passing Dev parts declined geometry
  and 740 depend on the `dup-pin` inference; see
  [Results in detail](#results-in-detail).
- **Exact STEP is a separate research track.** The per-part Rule 3 volume
  tolerance means a pass is not tight volume agreement, and an exact solid
  does not imply that its faces match CATIA's.
- **Baselines are never mixed.** The legacy held-out set is one repository;
  held-out v2 is 319 parts from never-seen repositories, measured once.

## Features

| Tool | What it does |
|---|---|
| `catpart-inspect` | Schema-v1 JSON for a part or product: header, container inventory, `document_name`, trailer |
| `catpart-export` | Decoded geometry as a binary PLY mesh plus an `export-summary-v1` JSON with a `quality` block; classified failures exit 1 with an `error_class` |
| `catpart-describe` | One structured description of a file: units, bbox/area/volume, feature and parameter inventory, assembly instances, face-group surface families and the known unknowns of the format |
| `catpart-diff` | `version-diff-v1` JSON between two files; `--sections` adds container changes and mesh distance |
| `catpart-rewrite` | Round-trip writer v0: refuses to write when any byte is not covered by a documented span |
| `catpart-fitness` | The corpus fitness protocol (ADR-0001), run from the repository root |
| [Part viewer](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html) | Drag a `.CATPart` into the browser: orbit/zoom, wireframe/solid, metadata panel, curve overlay, in-browser sanity gate, and a badge when an export is partial or inferred |
| Assembly viewer | Drop a `.CATProduct` with its parts folder or `.zip`: decoded instance transforms, GPU instancing, exploded view and a 4-state classification tree |

## Quick start

Requires Python ≥ 3.11. No CATIA installation, no license needed.

```console
$ pip install .
$ catpart-inspect model.CATPart              # container map and metadata (JSON)
$ catpart-export model.CATPart -o mesh.ply   # mesh + export summary (JSON)
$ catpart-describe model.CATPart             # one readable description of the file
$ catpart-diff A.CATPart B.CATPart --json    # what changed between two versions
```

No install at all: open the
[browser viewer](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html)
and drop a file onto it. It runs entirely in WebAssembly; nothing is uploaded.

## Limitations

These are documented negatives, each recorded in a committed artifact. The
terminal-scope statement is [ADR-0004](docs/adr/0004-terminal-state-web-viewer.md).

- **Exact geometry or manufacturing (B-rep, STEP AP203/AP214 solids).** The
  default output is triangles. Exact STEP is opt-in research: the Phase 7
  close measured 0/1,442 exact solids, dyn-125 later 530/1,381 (38.38%) and
  N-401 609/1,381 (44.10%) under the current Rule 1 contract. The shipped STEP
  surface is faceted (53/1,442) and carries no product structure
  ([progress](docs/exact-step-progress.md), [ROADMAP](docs/ROADMAP.md),
  [v1.0 release notes](docs/releases/v1.0.md)).
- **Metrology and tolerances.** An L2 pass certifies a non-empty manifold
  mesh, never surface completeness or distance to the real geometry.
  85 passing Dev parts declined geometry and 740 depend on the `dup-pin`
  inference; only two parts have a valid external reference. Always read the
  export summary's `quality` block and warnings.
- **Files whose payload holds no meshable content.** Phase 4 byte-closed the
  failure families: 128 no-pool stores carry zero facet records, 125
  missing-locator headers are unreachable by construction, and the UV family's
  element coordinates are not in the payload. No decode rule can export
  geometry the payload does not hold ([ROADMAP](docs/ROADMAP.md),
  [v1.0 release notes](docs/releases/v1.0.md)).
- **Reading the L3 headline as decoded geometry.** 23/23 is construct
  coverage (14 decoded, 3 documented-negative, 6 documented-open), not "all
  decoded". No aggregate corpus rate exists for L3, the six opens' ceilings
  are bounds, and the L3 quadrics are fitted to CATIA's stored triangles
  rather than read as exact B-rep records
  ([L3 claims](docs/evidence/data/br6-l3-claims.csv),
  [vocabulary provenance](docs/agents/br6-vocabulary-provenance.md)).
- **CATIA V5 R18, pre-R15 or R25+ files.** R18 passes 48.3%; files with no
  version marker (154 of 240 carry only V5R8–R14 tokens) pass 78.3%; R25–R32
  have 5 parts in Dev and the no-marker band is 0/7 in held-out v2; R33–R35
  are untested because no candidate source was found
  ([held-out v2](docs/design/heldout-v2.md)).
- **Geometry from a `.CATProduct` itself.** Products carry no geometry store
  (census 0/382); the assembly viewer resolves structure, placement and
  transforms, not product geometry.
- **Instance placements the binary cannot attribute.** They are classified
  `undecodable` and shown without a placement, never masked as identity
  ([W9 oracle](docs/evidence/2026-11-22-w9-step-assemblies.md)).
- **As a converter of record.** For most parts there is no ground truth; the
  viewer is a partial decode inspector, not a CAD viewer. The figures above
  are sanity rates, not accuracy.

## Results in detail

<details>
<summary><b>Exact STEP: three scoreboards, never combined</b> (Dev 2026-12-13 · TR-1700 2026-12-07)</summary>

The project measures whether decoded CATIA geometry can produce exact,
OCCT-valid STEP solids. This work is separate from the shipped faceted mesh
export.

| Measure | Latest measured result | What it means |
|---|---|---|
| Whole Dev corpus (1,381 parts) | **609 exact of 1,381 (44.10%)**, measured 2026-12-13 (N-401) under the current Rule 1 contract: 79 parts gained and none lost against dyn-125, which measured 530/1,381 (38.38%) on 2026-12-09. Historical wave 5 was 502 (36.35%) under the earlier contract. | Current exact-solid score with the applied Rule 3 volume tolerance persisted per row. That tolerance is per-part (max 8.617412), so 389 exact rows have a relative volume error above 1e-4 and 45 exact rows carry an applied tolerance above 0.1: a pass is not tight volume agreement ([N-401 note](docs/evidence/2026-12-13-n401-dev-rerun.md), [parts CSV](docs/evidence/data/n401-dev-parts.csv); earlier [dyn-125 note](docs/evidence/2026-12-09-dyn-125-current-rule1-dev.md), [parts CSV](docs/evidence/data/dyn-125-dev-parts.csv)). The wave-5 comparison is observational, not causal. |
| Opt-in record-set probe | Historical bounded probe: the dyn-81 run recorded **92/92 candidates + 2 controls** passing Rules 1–3; 984 emitted faces across 94 rows ([note](docs/evidence/2026-12-08-dyn-81-record-set-exact.md), [summary CSV](docs/evidence/data/dyn81-record-set-exact-summary.csv)). | Not a corpus figure: these are 94 record-set rows, not 94 corpus parts or proof that record sets are CATIA bodies. It predates the corrected Rule 1 and has not been rerun. |
| TR-1700 / Issue #83 | **Latest committed verdict (wave-6 re-eval, dyn-51, 2026-12-07): 0/9 STEP files** exceeded 50% matched oracle faces (strict and half-cylinder metrics). Half-cylinder matched **14,098/442,668 faces (3.18%)**. Target: at least 5/9 ([wave-6 note](docs/evidence/2026-12-07-issue83-wave6-reeval.md), [summary CSV](docs/evidence/data/issue83-wave6-summary.csv)). | The verdict predates the Rule 1 correction; a rerun under the current contract is still pending. Exact-solid validity does not imply oracle-face matching. |

The L3 quadrics (cylinders, cones, spheres) counted as "decoded" are
recognized from the tessellation, not read as exact B-rep records; the
Phase 7 close-out baseline of 0/1,442 exact STEP solids (2026-11-18) is
historical. Definitions, the changes merged to `main` and next steps are on
the [exact STEP progress page](docs/exact-step-progress.md).

</details>

<details>
<summary><b>What an L2 pass means: quality breakdown</b> (Dev, 1,381 parts)</summary>

In the current tree every L2 failure is a part with **no mesh at all**: the
exporter refuses any record that would break the manifold check and filters
degenerate members, so the manifold and degenerate checks never fail. An L2
pass therefore means "the part produced a non-empty mesh"; it does not
measure completeness or distance to the real geometry. Classes are exclusive
(each part counted once). L2 status and quality categories come from accepted
run `20261212T020324Z-9a461f`; loss and inference come from the export
summary's `quality` block on the same `src/`, the same definition the
viewer's badge uses.

| Class | Parts | Share |
|---|---:|---:|
| Pass, `quality` complete: nothing declined, nothing inferred | 515 | 37.3% |
| Pass, declined geometry only | 25 | 1.8% |
| Pass, `dup-pin` inferred welds only | 680 | 49.2% |
| Pass, declined geometry **and** `dup-pin` welds | 60 | 4.3% |
| Fail, no mesh (`empty-mesh` 72, `missing-geometry-store` 19, `empty-geometry-store` 10) | 101 | 7.3% |
| **Total** | **1,381** | 100% |

Overlapping views of the same rows: 85 passing parts declined geometry
(25 + 60) and 740 rely on `dup-pin` welds (680 + 60).

**Two counts, two definitions.** The 85 are parts whose `quality` block names
any declined unit, including curve-entry loops with no coordinates and refused
route records, which have no measurable area. The honesty audit's earlier
"121" used a different set of warning classes (it counted
`unused-pool-vertices` and degenerate `members-filtered` warnings, which lose
no surface, and left out refused route records); the current 85-part count
supersedes it. `dup-pin` welds a curve-entry skip slot to the preceding
written vertex; its own evidence rates it 95.6% on the loops that can be
checked, and 90.4% of the welded loops cannot be checked
([curve-entry analysis](docs/evidence/2026-11-12-curve-entry-analysis.md)).

**External references.** Only two references are the same tessellation as
their part (Audi R8, Ducati Motor). On the current decoder both are complete
to within 1 mm: **net missing area 0.02% (Audi) and 0.00% (Ducati)**. These
figures hold **only for those two parts**; elsewhere the 85 parts above
declined geometry and the 82 W26/W28 see-body parts (one repository) have no
oracle at all. Surface distance ours→ref is p95 0.00026 / max 0.00099 mm
(Audi) and p95 0.000035 / max 0.00081 mm (Ducati); ref→ours max is 18.5 mm on
Audi, at the 15 reference triangles the export lacks. With `dup-pin` disabled
they would miss **21.54% and 6.56%**. Every triangle the weld adds is an exact
reference triangle (57,498/57,498 and 22,367/22,367; the earlier "73–77%" was
W12's 1 µm rounding key, see
[Phase 4](docs/evidence/2026-11-29-phase4-fidelity-and-laws.md)).
Corpus-wide, the weld moves L2 by one part (1,247 → 1,246, measured before
W28) but carries 28.2% of the triangles of the dev parts that use it and 625
of their closed shells
([Phase 3 ablation](docs/evidence/2026-11-29-phase3-dup-pin-ablation.md); the
12–17% missing figures published earlier were measured on the 2026-11-22
tree, before the 4-bit law and W26).

**Declined area.** Declined geometry is measured in mm² as `F_int`, an upper
bound on missing area: 53 of 1,352 exporting Dev parts decline any (from the
2026-11-29 audit run; the current fitness report does not recompute it). It is
published as a distribution, because its tail holds misread records the guard
was right to refuse. Which decoding rules count as `law` (≥ 5 adopting parts
from ≥ 2 repositories) and which as `candidate` is recorded per rule, with the
measured adopters. Dodge Challenger is an `invalid-oracle` and is not scored
([Phase 4](docs/evidence/2026-11-29-phase4-fidelity-and-laws.md)).

</details>

<details>
<summary><b>L2 by CATIA version</b> (Dev)</summary>

| Version | Parts | Pass | Pass % | Clean | Declined only | `dup-pin` only | Declined + `dup-pin` | No mesh |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| R19–R21 | 948 | 932 | 98.3% | 238 | 3 | 631 | 60 | 16 |
| R15–R18 | 158 | 127 | 80.4% | 101 | 0 | 26 | 0 | 31 |
| No CNEXTINFOS marker (154 carry pre-R15 V5R8–R14 tokens) | 240 | 188 | 78.3% | 151 | 22 | 15 | 0 | 52 |
| R23–R24 | 30 | 28 | 93.3% | 22 | 0 | 6 | 0 | 2 |
| R25+ (R25, R26, R28, R32) | 5 | 5 | 100% | 3 | 0 | 2 | 0 | 0 |
| **All** | **1,381** | **1,280** | **92.69%** | **515** | **25** | **680** | **60** | **101** |

**Version blind spot:** modern releases are barely represented. R25–R32 total
**5 parts (6 files) in Dev and none in held-out**, and there is **no coverage
of R33–R35** (V5-6R2023 and later). Within R15–R18, R18 alone passes 14/29
(48.3%).

</details>

<details>
<summary><b>Two baselines, never mixed</b> (legacy held-out and held-out v2)</summary>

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
untested: no source was found ([held-out v2](docs/design/heldout-v2.md)).
Held-out v2 files, like the corpus, are used locally only; the repository and
the public site carry their metadata (sha256, source URL, license) and none of
their bytes.

</details>

<details>
<summary><b>Ceiling, assemblies and other notes</b></summary>

- The L2 population is parts-only: sampled products carry no geometry stores
  (0/37, documented negative,
  [geometry payloads](docs/evidence/2026-11-08-geometry-payloads.md)).
- Of the 101 failing Dev parts, 48 are documented negatives: 44 hold only
  unbounded reference planes (no surface to mesh) and 4 are non-CATPart stubs.
  The honest Dev ceiling under the current definition is therefore
  1,333/1,381 = 96.52%, a measured ceiling, not a result, and the denominator
  is not redefined
  ([dyn-129 census](docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md),
  [reference-plane negative](docs/evidence/2026-11-29-reference-plane-only.md)).
- Phase 4 closed on 2026-11-13 at the re-adjusted bar of 74.80% (original bar
  80%); the bar was set to the measured ceiling at the time
  ([close-out](docs/evidence/2026-11-13-phase4-close.md)). The accepted run of
  2026-12-12 added 31 Dev and 4 held-out passes with 0 regressions against the
  2026-11-29 baseline.
- **Assembly viewer.** P4 Assembly Bar met on the 2026-11-16 acceptance set
  ([bar](docs/evidence/2026-11-14-p4-assembly-bar.md),
  [spec](docs/specs/phase6-assembly-viewer-spec.md)). Transforms decode as
  `[tx, ty, tz, qw, qx, qy, qz]` (f64le, w-first quaternion). The S42 preview
  shows 756 reachable unique part meshes from a prebuilt package; it is not a
  reconstructed CATProduct occurrence tree or a placement-fidelity claim.
- Undecodable transforms are classified as such and unresolved parts are
  preserved in the instance tree. Against the submarine STEP oracle no rotated
  instance is shown as `identity` (fixed 2026-11-29: refuted identities 3 → 0).
  Cost: 20 instances of `MD-MTU-16V-652-MB81` moved from `identity` to
  `undecodable`, 17 of them siblings whose STEP placement is identity but not
  derivable from the bytes
  ([W9 correction](docs/evidence/2026-11-22-w9-step-assemblies.md)).
- **Parity detail.** On the full corpus (2026-11-29, `93760ce`), Python ≡
  native Rust covers the summary (parsed-equal), the PLY (byte-identical) and
  error classes; Python ≡ WASM covers the summary including the `quality`
  block, f32 vertex and u32 triangle buffers, and per-triangle native colors
  on the 80 parts that carry them. The first pass found 6 summary-only
  divergences, fixed before the second.

</details>

## Project status

**Active** ([ADR-0004](docs/adr/0004-terminal-state-web-viewer.md), amended
2026-11-29). The phased plan closed at `v1.0` (2026-11-18) and those phases
stay closed; the decoder and the browser viewer remain under active
maintenance, and exact STEP is an opt-in research track. Reported figures
carry their run date and tree. Feature-tree recovery, editable parameters and
exact B-rep are out of scope of the closed plan.

| Level / Phase | Deliverable | Status |
|---|---|---|
| L0 | Public corpus + byte-level triage with reproducible evidence | done (Phase 0/1) |
| L1 | Container/section map, metadata, container inventory, names | done (Phase 3, 2026-11-08) |
| L2 | Renderable meshes; **faceted STEP (triangle mesh, not exact B-rep)** | done (Phase 4, 2026-11-13); now 1,280/1,381 Dev |
| Phase 5 | Part viewer: client-side `.CATPart` parsing in WebAssembly, WebGL render | done (2026-11-14) |
| Phase 6 | Assembly viewer: client-side `.CATProduct` parsing, instancing, 3D placement | done (2026-11-16) |
| L3 | B-rep constructs: topology graph + **faceted STEP (not exact B-rep)** | done (Phase 7, 2026-11-18): 14 decoded · 3 negative · 6 open |

<details>
<summary>Spec-by-spec progress</summary>

Authoritative per-ticket state lives in the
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

</details>

## Architecture

Two implementations are kept in lockstep by the fidelity harness: the Python
reference (`src/catpart/`) and the Rust → WASM port (`port/`) that powers the
browser viewer. Changes to the geometry decoder land in both, with green
parity.

| Path | Contents |
|---|---|
| `src/catpart/` | Python reference implementation and the `catpart-*` command-line tools |
| `port/` | Rust → WASM port powering the browser viewer (toolchain pinned in `port/rust-toolchain.toml`) |
| `site/` | Project site, evidence pages and the browser viewer, published to the `gh-pages` branch |
| `docs/` | Format docs, ROADMAP, ADRs, specs, dated evidence notes |
| `fitness/` | `history.jsonl` + per-run reports (append-only) |
| `manifests/` | Corpus manifest CSV (metadata only, no corpus bytes) |
| `scripts/` | Triage scripts, fitness publication, acceptance runners, `check.sh` |
| `tests/` | Python test suite (corpus-free in CI) |

<details>
<summary>Assembly pipeline diagram</summary>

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

</details>

## Method

- **Corpus-driven.** Fitness is the share of the corpus that parses cleanly
  (L1), plus the L2 geometry-sanity share of parts whose export is sane
  (non-empty manifold mesh, finite bounding box; closed-volume-where-expected
  is reported as a component, not gated). Metrics move only through an
  accepted no-regret fitness run (ADR-0001).
- **Evidence-driven.** Every structural claim is tied to concrete byte ranges
  and file digests. Negative findings are recorded too, as dated evidence
  notes with their CSVs.
- **Interop-only reverse engineering.** We document observed structures; no
  proprietary code is redistributed. See [Legal](#legal).

## Development

```console
$ python -m venv .venv && .venv/bin/pip install -e '.[test,lint]'
$ scripts/check.sh    # pinned ruff + pytest + the port/ cargo suite (mirrors CI)
```

The corpus is never committed, downloaded or cached: CI runs fixture-free
(ADR-0003), and real fitness runs happen locally on the machine holding
`corpus/`, then publish to `gh-pages`.

Work is tracked in [GitHub Issues](https://github.com/MadManJohnSmith/catpart-parser/issues)
with the triage labels in [docs/agents/triage-labels.md](docs/agents/triage-labels.md).
Pull requests to `main` go through the required CI checks, including the
[protected paths](docs/agents/protected-paths.txt) rules for frozen ADRs,
manifests and append-only evidence. Agents working on the repository follow
[AGENTS.md](AGENTS.md). Domain terms are defined in [GLOSSARY.md](GLOSSARY.md).

## Documentation

| Doc | Contents |
|---|---|
| [docs/format/README.md](docs/format/README.md) | The reverse-engineered `.CATPart`/`.CATProduct` format documentation |
| [docs/exact-step-progress.md](docs/exact-step-progress.md) | Current guide to the exact STEP research track |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Phase-by-phase plan and status blocks |
| [docs/adr/](docs/adr/) | Architecture decision records (fitness protocol, Python-first parser, local fitness runs, web viewer and v1.0 closure, and later metric decisions) |
| [docs/specs/](docs/specs/) | Design authorities per phase (viewer, assembly viewer) |
| [docs/evidence/](docs/evidence/) | Dated evidence notes + claims CSVs behind every headline number |
| [docs/corpus-report.md](docs/corpus-report.md) | The public corpus: composition and triage summary |
| [docs/research/format-landscape.md](docs/research/format-landscape.md) | Survey of existing CATIA readers |
| [docs/releases/v1.0.md](docs/releases/v1.0.md) | v1.0 release notes and their scope statements |

## Legal

Reverse engineering a file format for interoperability. This project
redistributes no Dassault code and does not use leaked specifications. The
format documentation produced here is derived from observing real files and
documented tool behavior. CATIA is a trademark of Dassault Systèmes SE; this
project is not affiliated with or endorsed by Dassault Systèmes.

## License

[Apache-2.0](LICENSE), chosen for its explicit patent grant.
