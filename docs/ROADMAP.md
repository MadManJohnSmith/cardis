# ROADMAP — CARDIS

Goal: a free, open-source reader for CATIA V5 `.CATPart` / `.CATProduct`
binaries, growing in capability levels and terminating in a web viewer
that parses and renders these files entirely client-side. Each phase has
explicit acceptance criteria; a phase is done when they pass, not
before. The terminal state, the closure definition and the bar revision
rule are defined in **Terminal state and closure** below (owner
decision 2026-11-10, ADR-0004).

## Status at a glance

**Active** ([ADR-0004](adr/0004-terminal-state-web-viewer.md), amended
2026-11-29). The phased plan closed at `v1.0` (2026-11-18) and those phases
stay closed; the decoder and the browser viewer remain under active
maintenance, and exact STEP is an opt-in research track. Reported figures
carry their run date and tree. Feature-tree recovery, editable parameters and
exact B-rep are out of scope of the closed plan.

| Level / Phase | Deliverable | Status |
|---|---|---|
| L0 | Public corpus + byte-level triage with reproducible evidence | done (Phase 0/1) |
| L1 | Container/section map, metadata, container inventory, names | done (Phase 3, 2026-11-08) |
| L2 | Renderable meshes; **faceted STEP (triangle mesh, not exact B-rep)** | done (Phase 4, 2026-11-13); now 1,305/1,381 Dev (accepted run of 2027-01-02, [results](results.md)) |
| Phase 5 | Part viewer: client-side `.CATPart` parsing in WebAssembly, WebGL render | done (2026-11-14) |
| Phase 6 | Assembly viewer: client-side `.CATProduct` parsing, instancing, 3D placement | done (2026-11-16) |
| L3 | B-rep constructs: topology graph + **faceted STEP (not exact B-rep)** | done (Phase 7, 2026-11-18, closed at 14 decoded · 3 negative · 6 open); now 21 decoded · 2 negative · 0 open (accepted run of 2027-01-02, [results](results.md)) |

### Spec-by-spec progress

Authoritative per-ticket state lives in the
[issue tracker](https://github.com/MadManJohnSmith/cardis/issues).

| Spec | Scope | State |
|---|---|---|
| A — tooling & CI ([#8](https://github.com/MadManJohnSmith/cardis/issues/8)) | package skeleton, CLI, fixture generator, fitness runner, GitHub Actions, gh-pages | 6/6 done (2026-11-09) |
| B — format inference ([#9](https://github.com/MadManJohnSmith/cardis/issues/9)) | container table & trailer, header/tail semantics, payload blocks, CGMGeom/CATCGRCont, R19 vs R21, format doc v1 | 6/6 done (2026-11-09) |
| C — L1 parser ([#10](https://github.com/MadManJohnSmith/cardis/issues/10)) | schema v1 + baseline, feature tree, names/units, acceptance, publication | 5/5 done (Phase 3, 2026-11-08) |
| D — L2 geometry ([#28](https://github.com/MadManJohnSmith/cardis/issues/28)) | store navigation, vertex pool, primitive semantics, export CLI, L2 fitness, grind to bar | 6/6 done (Phase 4, 2026-11-13; 92.69% after the full-XYZ see-body fallback, plus the post-v1.0 fixes, the 4-bit facet law, W26 and W28) |
| E — WASM viewer ([#39](https://github.com/MadManJohnSmith/cardis/issues/39)) | Rust toolchain, L1/L2 port + fidelity harness, composite decode, WASM boundary + viewer shell, in-browser reproduction, publication | 7/7 done (Phase 5, 2026-11-14) |
| F — assemblies ([#45](https://github.com/MadManJohnSmith/cardis/issues/45)) | product census, pairing law, transforms & instance binding, WASM product core, multi-file ingestion, 3D placement, UI + classification tree, headless Playwright acceptance | 12/12 done (Phase 6, 2026-11-16) |
| G — B-rep ([#47](https://github.com/MadManJohnSmith/cardis/issues/47)) | B-rep construct vocabulary, per-construct decode, topology graph + faceted STEP, L3 close | 6/6 done (Phase 7, 2026-11-18) |



## Phase 0 — Corpus (L0)

Build a diverse, reproducible corpus of public CATIA V5 files.

- Source public `.CATPart` files (model-sharing sites, university course
  archives, open repositories) covering multiple CATIA V5 release lines
  (e.g. V5R19–V5-6R2024) and domains (mechanical parts, sheet metal,
  products/assemblies).
- Target: ≥ 100 files, multi-version coverage.
- Every file is recorded in `manifests/corpus-manifest.csv` with SHA-256,
  source URL, reported CATIA version, size. Binaries live in gitignored
  `corpus/`; only manifests are committed.

**Acceptance:** manifest complete, spot-check digests reproduce, version
coverage summarized in `docs/corpus-report.md`.

**Status (2026-11-07): met.** `manifests/corpus-manifest.csv` records
**1,824 unique rows = 1,442 parts + 382 products**, from 2,527 downloads
(703 duplicate copies deduped), split dev 1,751 / held-out 73 per ADR-0001
(grouped by repo/author). Version coverage in `docs/corpus-report.md`:
41 distinct detected tokens spanning V5R15–V5R24, **1,480/1,818 = 81.4%**
(1,402 in the first 8 KB + 78 from the 64 KB fallback), 338 `unknown`
(backfill ticket #13). Update 2027-01-01: official
coverage is **1,739/1,818 = 95.7%** with the current detector, measured on
development files ([dyn-976](evidence/2027-01-01-dyn-976-version-census.md)); the
manifest column is older than the detector. Digests reproduce (Git-LFS oid at download + 10
random re-hashes, 0 mismatches); **1,818/1,824** carry the `V5_CFV2\0`
magic, and the 6 `magic_ok=no` misfits are itemised and excluded by
column, never deleted.

## Phase 1 — Byte-level triage (L0)

Reproducible evidence, not guesses.

- Inventory and hash every file; measure byte entropy per region; identify
  magic numbers, container boundaries, compression candidates.
- Compare structurally similar files (same author/version) to isolate
  per-object vs per-file fields.
- Record dated evidence notes under `docs/evidence/` referencing byte ranges
  and digests. Negative results are recorded too.

**Acceptance:** a written triage report identifying at least the outer
container structure and compression status, backed by evidence notes.

**Status (2026-11-07): met.** `docs/evidence/2026-11-07-container-triage.md`
records the outer structure with byte offsets and corpus counts (magic
`V5_CFV2\0` 0–8 in 1,818/1,818; big-endian length dword 8–12; `ff×8`
16–24 in 1,672/1,818 = 92.0%; plaintext `CATContainer` name table
~0x7e4–0xd00) and a section titled "Compression status (Phase 1
acceptance)": files are **not wholly compressed** (magic/table/version
marker/trailer plaintext; codec unknown, marked *inference*). The
similar-file comparison is recorded as a **negative with its parser
consequence** (common prefixes 9–11 B; no fixed offsets beyond the
32-byte header), and open questions are listed. Reproduction:
`scripts/triage/header_scan.py` → committed
`docs/evidence/data/header-scan.csv`. Extended 2026-11-08 by the
header/tail, container-tree, container-table+trailer, payload-layout,
kind-law and R19/R21 differential notes.

## Phase 2 — Structure inference (L1)

- Infer section layout: object containers, name/type tables, units,
  parameter blocks.
- Cross-validate inferred fields across the whole corpus (a field that only
  explains one file is not yet a field).

**Acceptance:** a draft format document (`docs/format/`) describing the outer
structure with evidence per claim.

**Status (2026-11-08): met** — `docs/format/` v1 (commit `812d630`): one
page per structural area (header, tail catalog, container table, trailer,
payload blocks, geometry) plus `validation.md` (cross-validation summary
across R15–R32, the R19/R21 differential verdicts, corrections register).
159 table claims — 121 established / 21 candidate / 17 open (live
inventory 2026-12-07, #34/#36/dyn-30/dyn-37; plus 19 paragraph claims) — every claim with
byte ranges, version scope, label and evidence link; consistency kept by
`scripts/triage/check_format_claims.py` (pinned by tests), which also
polices this headline against the live inventory. The document
alone supports implementing the outer structure + container-inventory
level that the shipped L1 parser emits.

## Phase 3 — L1 parser

- CLI `catpart-inspect <file>` outputting metadata + feature tree + units as
  JSON.
- A fitness runner that parses the full corpus and reports the clean-parse
  rate; CI keeps it visible.

**Acceptance:** ≥ 80% clean-parse rate on the corpus with stable JSON output.

**Status (2026-11-08): met** — measured as L1 clean-parse on Dev
(1751 non-held-out manifest files): **1745/1751 = 99.66%**, held-out
(Motor-V6) 73/73 = 100%, no-regret chain intact (ADR-0001) in
`fitness/history.jsonl` (4 rows: accepted baseline + 3 rejected
equal/no-op attempts under strictly stronger checklists and extended
output — the climb is strengthening at a constant scalar). Stable JSON:
schema v1, additive evolution, all clean outputs schema-valid.
Remaining 6 failures classified (ticket #26): all `magic_ok=no` corpus
junk (mislabeled non-CATIA files), none are parser bugs or undocumented
structures. The planned "feature tree + units" L1 output landed as the
measured reality allows: container inventory (`containers[]` with
base-class annotation) + `document_name`; units: documented negative
(2026-11-08 probe) — see `docs/format/container-table.md`,
`docs/format/payload-blocks.md` and the #24/#25 resolution comments.

## Phase 4 — L2 geometry

- Extract mesh/curve data; export to STEP or a renderable mesh format.
- Geometric sanity checks become part of fitness (no NaNs, closed volumes
  where expected).

**Acceptance:** subset of corpus exports geometry that a neutral viewer
renders sanely.

**Status (2026-11-13): CLOSED — the bar re-adjusted per the
pre-authorized rule.** G1-G5 closed 2026-11-10 (L2 fitness shipped,
baseline 76/1,381 = 5.50%). The #34 grind landed 15 stages (each
independently reviewed, linear history, fitness rows append-only):
per-rep pool absorption + width laws (u24be, plane tiebreak),
locator recovery + the other-container extension, the composite
table-walk / per-rep / raw-array decode laws, the E0 curve-entry
law, the element-space law (beyond-pool refs = point-region
indices), and the owner-authorized dup-pin-ALL + unordered-dedup
levers. Final accepted row `20261113T231506Z-c2ab64`: **Dev
1,033/1,381 = 74.80%, held-out 56/61, exports 1,173**; L1 flat
throughout. The 80% bar (1,105) is unreachable: stages 11-14
byte-closed every remaining family (128 no-pool stores carry ZERO
facet records — structurally incapable; 125 missing-locator
headers unreachable-by-construction; the UV family's element
coordinates are not in the payload; the not-manifold failures are
content-fins/coplanar books in the bytes; the measured residual
ceiling (+32) landed exactly in stage-15). Under the pre-authorized
bar-revision rule the L2 bar re-adjusts to the measured ceiling
**74.80% (margin 0)** with documented negatives. The per-class
failure table and the render-sanity gate (G3-precedent software
render, PASS on a 6-store Dev subset incl. the stage-15 flips):
[docs/evidence/2026-11-13-phase4-close.md](evidence/2026-11-13-phase4-close.md).
Acceptance "a subset of corpus exports geometry that a neutral
viewer renders sanely": met (the G3 facet-soup PASS + this gate).
The decode climb chart lives on the GitHub Pages site
(`grind.html`); follow-up items are tracked as post-v1.0 tickets
(the CSV-quoting repair of 6 landed claims CSVs and the unpinned
families' research notes are the named debts).

## Phase 5 — Web viewer, parts (L2 delivery surface)

A browser viewer that opens arbitrary `.CATPart` files with 100%
client-side parsing at native-level fluidity. Owner decision
(2026-11-10): upfront cost is accepted in exchange for performance and
experience; the decode pipeline is ported to Rust compiled to WASM
(ADR-0004).

- Port the decode pipeline: header, container table, trailer, nested
  store, vertex pool, primitive/facet semantics, composite index space.
  The Python package remains the reference implementation and the
  fitness seam (ADR-0001 untouched) — the port must prove it produces
  what the validated implementation produces (**Fidelity**, see
  GLOSSARY).
- Fidelity harness: port output (mesh + JSON) identical to the Python
  reference over the corpus, measured on the machine holding `corpus/`
  (ADR-0003 — never in CI); CI covers the port with the synthetic
  fixtures from A2.
- Viewer shell: render layer (e.g. Three.js) + WASM glue; orbit/zoom,
  wireframe/solid, mesh sanity in the browser; metadata panel rendering
  the schema-v1 JSON (document name, detected version, container
  inventory); curve overlay of the decoded polyline tables. Static
  hosting on `gh-pages`; no server.
- In-browser reproduction: an automated local run (headless browser)
  over the L2 population; its in-browser sanity rate must equal the
  published L2 scalar within a declared margin.

**Acceptance:** Fidelity-1 on the corpus (0 mismatches vs the Python
reference); in-browser sanity = published L2 scalar ± declared margin;
mesh, metadata panel and curve overlay operational in the browser;
every failure classified, never hidden.

**Status (2026-11-14): CLOSED — acceptance met in full.** V0-V5
landed (#51/#40/#41/#42/#43/#52, each independently reviewed): the
decode pipeline is ported to Rust compiled to WASM (`port/`, ADR-0004)
— the numeric contract (spec §2.2), the classified error seam and the
byte-identical PLY writer included — and the in-browser reproduction
met the owner-declared margin **0** digit-for-digit (declared pre-run
per spec §3.4/§11). The V6 close (#44): the **Fidelity-1 corpus run —
one run, one CSV, both slices, full populations: 3,266/3,266 match, 0
mismatches, 0 harness-errors** (L1-JSON 1,824/1,824 = ALL manifest
rows incl. products and the magic_ok=no junk, the one junk failure
reproduced as `crash` on both sides; L2-export 1,442/1,442 = ALL
kind=part rows — 1,173 byte-identical-PLY exports + 269 classified
double refusals agreeing pairwise: `undecoded-variant` 144,
`missing-geometry-store` 125), wall-clock 255.9 s measured against
the ≤ 2 h budget
([docs/evidence/2026-11-14-v6-fidelity-full-corpus.md](evidence/2026-11-14-v6-fidelity-full-corpus.md),
CSV `docs/evidence/data/v6-fidelity-full-corpus-claims.csv`); the
in-browser sanity = the published L2 scalar ± 0 per split (V5 #52:
dev 1,033/1,381, held-out 56/61, WITHIN exact — cited, not re-run);
mesh, metadata panel and curve overlay accepted in the browser by
V4's scripted Playwright checks; every failure classified, never
hidden (the classified vocabulary reproduced at the seam and displayed
by the viewer). **The viewer is live on gh-pages** via the unchanged
publish flow (§5): publication commit `e8c0ebc` — `viewer/` (11
files incl. the committed pkg wasm + vendored three.js) byte-identical
to `site/viewer/`. No-regret untouched: the phase changes no fitness
row — the Python reference is unmodified, L1/L2 scalars stand (run
`20261113T231506Z-c2ab64`). The full acceptance checklist against #39's
verbatim criteria:
[docs/evidence/2026-11-14-v6-phase5-close.md](evidence/2026-11-14-v6-phase5-close.md).

## Phase 6 — Assemblies

`.CATProduct` support in the viewer: load a product, resolve its
referenced parts, place instances. New format territory — today a
documented negative (products carry no geometry store, 0/37 sampled;
the container table carries no instance hierarchy, ticket #24).

- Census first (the Phase 4 method): classify 100% of the corpus
  product population by root cause — link tables (e.g.
  `CATXDocLinkCont`), instance records, transforms, what is absent —
  with per-part byte evidence and ceiling arithmetic.
- Decode the link/transform model the census supports; the viewer grows
  an assembly mode (the user supplies the product and its referenced
  part files together).

**Acceptance:** census closed (100% classified, notes + CSVs committed);
an assembly bar derived from the census arithmetic and met in the
viewer under the same mechanical rules; documented negatives for
everything the census shows unreachable.

**Status (2026-11-16): CLOSED — acceptance met in full.**
- **P1 (#46) Product Census closed**: 382/382 product rows classified (380 CATIA + 2 misfits). Verified 0/382 geometry stores, 0/374 name-table hierarchy, located assembly records (Law B string pool `len = chars+1` on 380/380; block strings with 261 product doc refs; `CATXDocLinkCont` 2/382). Review PASS ([docs/evidence/2026-11-14-p1-product-census.md](evidence/2026-11-14-p1-product-census.md)).
- **P2 (#53) Structure Pool Pairing Law closed**: framing `fe 7c 02 <u32le ln>`, SHORT/LONG typed items, identity triples 216/253 FACT (180/253 bare adjacency inference), `_Position` absence proven, ceiling reconciled as 191 framed + 69 legacy ([docs/evidence/2026-11-14-p2-pool-pairing.md](evidence/2026-11-14-p2-pool-pairing.md)).
- **P4 Assembly Bar Declared**: [docs/evidence/2026-11-14-p4-assembly-bar.md](evidence/2026-11-14-p4-assembly-bar.md) (1: 100% instance structure agreement on 253 framed; 2: PartNumber resolution by part number without hiding; 3: placement with DECODED transforms — NO identity-fallback masking for undecodable transforms).
- **P2.5 Transform Encoding probe closed**: `[tx, ty, tz, qw, qx, qy, qz]` in `f64le`, unit quaternion `|‖q‖²−1| ≤ 1e-9`, w-first `(w, x, y, z)` proven across 504 corpus contradictions, carrier class `Cont_*` tail regions ([docs/evidence/2026-11-14-p25-position-encoding.md](evidence/2026-11-14-p25-position-encoding.md)).
- **P2.6 Instance Binding probe closed**: 129B/81B record strides, container tiling (420B in `91fe`), count discrepancy solved (lengua 143 dot names = 112 constraints + 31 instances), binding laws established ([docs/evidence/2026-11-16-p26-binding-probe.md](evidence/2026-11-16-p26-binding-probe.md), [docs/evidence/2026-11-16-p26-binding-review.md](evidence/2026-11-16-p26-binding-review.md)).
- **Legacy R15 decode closed**: `8d 81` inline matrix stream and $\mathrm{SO}(3)$ orthogonality verified across 45 R15 and 220 unoverridden files ([docs/evidence/2026-11-16-r15-position-review.md](evidence/2026-11-16-r15-position-review.md)).
- **CB0001 Catalog Census verified**: 12 claims verified with 100% agreement on 44 files ([docs/evidence/2026-11-16-cb0001-catalog-review.md](evidence/2026-11-16-cb0001-catalog-review.md)).
- **Design Authority**: [docs/specs/phase6-assembly-viewer-spec.md](specs/phase6-assembly-viewer-spec.md) committed at `a2f6b55`.
- **Implementation pipeline (P3-V0 through P3-V6) delivered & verified**:
  - `P3-V0`: Rust product core framing, pool and pairing in `port/src/product/` ([docs/evidence/2026-11-16-p3-v0-core-review.md](evidence/2026-11-16-p3-v0-core-review.md)).
  - `P3-V1`: Transform record decoders & instance binding engine ([docs/evidence/2026-11-16-p3-v1-transforms-review.md](evidence/2026-11-16-p3-v1-transforms-review.md)).
  - `P3-V2`: WASM boundary exposing `decode_product_structure` ([docs/evidence/2026-11-16-p3-v2-wasm-review.md](evidence/2026-11-16-p3-v2-wasm-review.md)).
  - `Fixtures`: Synthetic multi-file assembly fixtures generator (`src/catpart/fixtures_assembly.py`) covering 4 canonical fixtures (canonical spatial, identity, partial, undecodable).
  - `P3-V3 & P3-V4`: Multi-file drag-drop/folder/zip ingestion, virtual file catalog, 3D spatial scene graph with instancing and zero-redundancy GPU geometry sharing ([docs/evidence/2026-11-16-viewer-assembly-pipeline-review.md](evidence/2026-11-16-viewer-assembly-pipeline-review.md)).
  - `P3-V5`: Assembly UI, hierarchical tree, 4-state classification tallies (`placed`, `identity`, `unresolved`, `undecodable`), and strict anti-masking invariant ([docs/evidence/2026-11-16-p3-v5-assembly-ui-review.md](evidence/2026-11-16-p3-v5-assembly-ui-review.md)).
  - `P3-V6`: Headless Playwright acceptance runner (`scripts/assembly_viewer_acceptance.py`, `tests/test_assembly_acceptance.py`) independently verified PASS WITH FINDINGS ([docs/evidence/2026-11-16-p3-v6-acceptance-review.md](evidence/2026-11-16-p3-v6-acceptance-review.md)), confirming all 5 clauses of Spec §9.2 digit-for-digit.

## Phase 7 — B-rep (L3)

Precise B-rep extraction (exact solids, surfaces, curves; e.g. STEP
export). The L3 Fitness definition stays ADR-0001's construct coverage
with one finite-making amendment (owner decision 2026-11-10): the
denominator is the construct vocabulary **frozen by this phase's
census**, not the open-ended `docs/format/` inventory — the old
"may remain partial indefinitely" is retired.

- Census first: classify the geometry-store population at B-rep level
  and freeze the construct vocabulary the corpus contains.
- One decode ticket per construct class the census produces; every
  construct ends either decoded with verified semantics or closed with
  a documented negative plus published ceiling arithmetic.
- Parametric recipe recovery (features, sketches, editable parameters)
  is explicitly out of scope for this phase (documented negative; the
  Phase 3 specification-tree negative stands).

**Acceptance:** 100% of the frozen vocabulary resolved (decoded or
negatived); the L3 headline reported alongside L1/L2 under no-regret;
the corpus rate is reported alongside and never gates.

**Status (2026-11-18): CLOSED — 23/23 constructs resolved; L3 headline
23/23 accepted under no-regret.** BR1 froze the 23-construct vocabulary
(#48); BR2–BR5 decoded the planar, curve, quadric and CGM slices
(#54–#57); BR6 assembled the topology graph + STEP exporter, decoded
`TOP-03` Shell as a derived partition law and closed the L3 level
(#58). Final row `20261118T171127Z-0882ce` (`tool_version 1.0.0`,
`accepted: true`, `reason: L3 recorded with L1/L2 intact`): **L3 23/23**
(14 decoded · 3 documented negative · 6 documented open · 0 candidate),
L1 and L2 unchanged at **1,745/1,751 Dev + 73/73** and **1,033/1,381 =
74.80% + 56/61**. The documented opens each publish a ceiling: CRV-04/05
on the 357-file conic carrier, CRV-08 on the 1,277-file/1,573,239-record
curve superset, SRF-05/06 and SRF-07 on the 67,919-loop classified total
(the earlier 4,289 "ceiling" was false and is withdrawn). The graph
refuses rather than invents: **0/76** closed shells satisfy the
loop-segment B-rep pairing law, **exact STEP exports 0/1,442** parts at
the 2026-11-18 Phase 7 close-out, and `facet` mode 53/1,442. The old exact
STEP figure is a dated baseline, not a current post-v1 corpus result. Exact
STEP research resumed separately; the instrumented dyn-125 run measured
530/1,381 (38.38%, 2026-12-09) with the applied Rule 3 volume tolerance
persisted per row. The separate TR-1700 face-fidelity verdict was measured
again under the current contract on 2026-12-21 and is still negative, 0 of 9; see
[docs/exact-step-progress.md](exact-step-progress.md). Disclosure: 8 of the frozen vocabulary's 23
count/rate cells have no committed generator
(`docs/agents/br6-vocabulary-provenance.md`); the L3 headline is
row-level construct coverage and does not rest on them, and the corpus
rate (21,659/33,166 = 0.6530) is reported and never gates. Evidence:
[docs/evidence/2026-11-18-phase7-close.md](evidence/2026-11-18-phase7-close.md).

## Terminal state and closure (owner decision 2026-11-10; ADR-0004)

The project is **100% done** when, in order:

1. **Phase 4 (L2)** closed: the 80% Dev bar met under no-regret on
   Held-out with every failure classified — or the bar re-adjusted by
   the pre-authorized rule below (CLOSED 2026-11-13).
2. **Phase 5 (viewer, parts)** acceptance met (CLOSED 2026-11-14).
3. **Phase 6 (assemblies)** acceptance met (CLOSED 2026-11-16).
4. **Phase 7 (B-rep)** acceptance met (CLOSED 2026-11-18).
5. **Closure artifacts shipped**: tag `v1.0` + release notes; final
   fitness report published (gh-pages); this ROADMAP with every phase
   closed or negatived; corpus frozen (the verified 2026-11-07 backup
   stands); remaining issues labelled `post-v1.0`.
   **Shipped 2026-11-18** — tag `v1.0` at `a8048c1`, release notes
   [`docs/releases/v1.0.md`](releases/v1.0.md); gh-pages republished
   from the v1.0 row with the L3 series live; #50 carries `post-v1.0`.

The repo stays public and usable. **Amended 2026-11-29 (ADR-0004):** the
"no maintenance promise" is withdrawn — the decoder and the viewer are
actively maintained after `v1.0`; closed phases stay closed and new work
gets its own ticket and acceptance.

**Pre-authorized bar revision rule.** If a phase's census + decode
demonstrate, with published ceiling arithmetic, that the reachable
ceiling is below that phase's bar, the bar is re-adjusted to
ceiling − declared margin and the phase closes with documented
negatives (corrections recorded, never massaged). First applied to the
L2 80% bar: the composite numbering law is candidate, and the located
cap is 75.2% if it fails (2026-11-10 census,
`docs/evidence/2026-11-10-l2-grind-classification.md`).

## Long-term track — CAD agent (post-v1.0; owner decision 2026-11-29)

Goal: an agent that can **create, edit and diff** CATIA V5 files
natively. Accepted as long-term and costly; it is new work under the
2026-11-29 amendment above (own tickets, own acceptance), and no closed
phase reopens. Parent issue: [#81](https://github.com/MadManJohnSmith/cardis/issues/81).

Starting point (2026-11-29): diffing is feasible on the read side today
(prototype `scripts/triage/catpart_diff.py`, branch
`fleet/d1-catpart-diff`), but it cannot see the feature tree and compares
the stored tessellation. Since N-533 (2026-12-14) the prototype is merged
into the package: `catpart-diff A B --json` (version-diff-v1), with
`--sections` for its container and mesh-distance sections. Native
create/edit is not feasible short-term: the parser is read-only, the
specification tree is a documented negative, and only CATIA can validate a
written file. The Phase 7 close-out recorded
0/1,442 exact STEP solids; post-v1 exact STEP research is tracked separately
in [docs/exact-step-progress.md](exact-step-progress.md), where the instrumented
dyn-125 run measured 530/1,381 (38.38%, 2026-12-09) with the applied Rule 3
volume tolerance persisted per row.
Exact-geometry feasibility: `docs/agents/brep-feasibility.md` (branch
`fleet/x1-brep-feasibility`), "partially feasible".

| Phase | Issue | Acceptance (summary) |
|---|---|---|
| 1. CATIA as acceptance oracle + differential pair corpus | [#82](https://github.com/MadManJohnSmith/cardis/issues/82) | scripted A/B pair generation with CATIA's own report; ≥ 30 committed pair descriptions |
| 2. Finish the read side (exact geometry + specification tree) | [#83](https://github.com/MadManJohnSmith/cardis/issues/83) | > 50 % faces matched on ≥ 5/9 TR-1700 STEP references; changed parameter located byte-exact on ≥ 10 pairs |
| 3. Byte-identical round-trip writer | [#84](https://github.com/MadManJohnSmith/cardis/issues/84) | sha256-identical rewrite on a declared corpus share, Dev and Held-out |
| 4. Minimal native edits accepted by CATIA | [#85](https://github.com/MadManJohnSmith/cardis/issues/85) | `document_name`, then one parameter: opens and updates in CATIA on ≥ 10 files |
| 5. Parametric edits with CATIA-side regeneration | [#86](https://github.com/MadManJohnSmith/cardis/issues/86) | regenerated geometry matches a CATIA-made reference edit within a published tolerance on ≥ 10 parts |
| 6. Create files from templates | [#87](https://github.com/MadManJohnSmith/cardis/issues/87) | ≥ 20 generated parts across ≥ 3 feature types open and update in CATIA |
| 7. The agent (inspect, diff, edit, create, validate) | [#88](https://github.com/MadManJohnSmith/cardis/issues/88) | evaluation set judged by the evaluator's own diff, never the agent's self-report |

Phases run in order; phase 2's exact-geometry half can start now.
