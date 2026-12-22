# CARDIS

Reader for CATIA V5 `.CATPart`/`.CATProduct` binaries built by reverse
engineering the file format for interoperability, without a CATIA
installation. Work is corpus-driven (fitness over a fixed file set) and
evidence-driven (every format claim tied to observed bytes).

Terms are alphabetical and one to three sentences each; every entry links
its authoritative source. `_Avoid_` lists names the project does not use.
An entry whose meaning is still under measurement says so.

## Terms

**Anti-masking invariant**:
The non-negotiable rule that instances with undecodable or missing placement
transforms must never be placed silently at origin `[0,0,0]` or assigned an
identity matrix; they must display classified as `undecodable` in the
classification tree.
_Avoid_: fallback to origin, default identity
Source: [docs/evidence/2026-11-14-p4-assembly-bar.md](docs/evidence/2026-11-14-p4-assembly-bar.md), [docs/format/DICTIONARY.md](docs/format/DICTIONARY.md)

**Assembly Bar (P4 Bar)**:
The three-clause standard governing Phase 6: (1) 100% instance structure
agreement against the committed pairing law on framed products; (2)
PartNumber resolution without omission (unresolved parts remain classified in
the tree); (3) 3D placement strictly with decoded transforms — zero
identity-fallback masking.
_Avoid_: loose assembly threshold, best-effort placement
Source: [docs/evidence/2026-11-14-p4-assembly-bar.md](docs/evidence/2026-11-14-p4-assembly-bar.md)

**Clean parse**:
A file parse that terminates without error, emits JSON valid against the
repo's versioned schema, and satisfies the minimal invariants (units present,
feature tree present when the file has one). L1's Fitness is the share of the
Corpus that is a Clean parse.
_Avoid_: successful parse, exit-0 parse
Source: [docs/adr/0001-fitness-protocol.md](docs/adr/0001-fitness-protocol.md), [src/catpart/fitness/invariants.py](src/catpart/fitness/invariants.py)

**Compact see-body face-GP (W26)**:
The `CATSeeBodyCont`/`CATBRepModeContainer` geometry stream of the official
empty-mesh parts: a `04 04 fd ff` node declares its vertices through a 2-bit
LCP table (`a5 d4 68 53` header, `u32le write_count`), then `0x51`/`0x50`
CAT3DFaceGP records reference that node's own element space. Exports only
when every node walks exact, each accepted record closes byte-exact and the
merged mesh is manifold.
_Avoid_: seebody store, compact mesh
Source: [docs/evidence/2026-11-24-seebody-compact-face-gp.md](docs/evidence/2026-11-24-seebody-compact-face-gp.md)

**Constraint**:
A named assembly relation stored as a framed product-stream name
(`Coincidence.N`, `Offset.N`, `Fix.N`, `Angle.N`, `Contact`). The vocabulary
is enumerated per product, but which instances a constraint relates is a
documented negative and the `Offset` distance is not a confirmable adjacent
f64.
_Avoid_: relation record
Source: [docs/format/DICTIONARY.md](docs/format/DICTIONARY.md), [docs/evidence/2026-12-07-spec-tree-product-vocab.md](docs/evidence/2026-12-07-spec-tree-product-vocab.md)

**Construct**:
A documented structural element of the CATIA V5 format (a section type, a
table, a parameter block). L3's Fitness is the share of Constructs in
`docs/format/` that the parser supports with verified semantics.
_Avoid_: feature, element
Source: [docs/adr/0001-fitness-protocol.md](docs/adr/0001-fitness-protocol.md), [docs/format/README.md](docs/format/README.md)

**Container**:
A named section of the CATIA V5 container format (e.g. `CATProdCont`,
`CATFeatCont`), listed in the file's plaintext container-name table.
_Avoid_: chunk, block
Source: [docs/format/container-table.md](docs/format/container-table.md)

**Corner refit**:
Re-projection of a shell corner vertex onto its incident analytic surfaces
(3×3 exact solve for planes, Gauss-Newton/truncated SVD for quadrics) under a
fixed **2e-3 mm displacement budget**; failures are refused with specific
`corner-refit-*` labels.
_Avoid_: vertex snapping, corner smoothing
Source: [docs/evidence/2026-12-07-corner-refit-root-cause.md](docs/evidence/2026-12-07-corner-refit-root-cause.md), [src/catpart/brep/exact_solid.py](src/catpart/brep/exact_solid.py)

**Corpus**:
The fixed set of public `.CATPart`/`.CATProduct` files the project measures
itself against, recorded as digests and source URLs in a manifest; binaries
are never committed.
_Avoid_: file set, dataset
Source: [manifests/corpus-manifest.csv](manifests/corpus-manifest.csv), [docs/adr/0001-fitness-protocol.md](docs/adr/0001-fitness-protocol.md)

**Dev split**:
The subset of the Corpus on which the Fitness headline is measured and
climbed. All design, fitting and debugging of the exact-STEP work runs on it.
_Avoid_: training set
Source: [docs/adr/0001-fitness-protocol.md](docs/adr/0001-fitness-protocol.md), [docs/agents/archive/exact-step-coding-plan-2026-12-06.md](docs/agents/archive/exact-step-coding-plan-2026-12-06.md)

**Dictionary confidence levels**:
The labels attached to every semantic claim: `confirmed` (byte-measured law at
≥0.98 or a hard invariant), `candidate` (measured below the bar or a plausible
decode), `inference` (interpretation of measured bytes, reasoning shown),
`negative` (measured absence) and `unknown` (no decode established). Only
`confirmed` is treated as a law; `candidate` and `inference` are explicitly not.
_Avoid_: fact/guess
Source: [docs/format/DICTIONARY.md](docs/format/DICTIONARY.md), [docs/evidence/2026-12-06-spec-tree-forensics.md](docs/evidence/2026-12-06-spec-tree-forensics.md)

**Documented negative**:
A recorded finding that something is absent or unreachable in the Corpus,
with byte evidence and a reproduction command; it closes a claim or a
Construct as definitively as a decode does.
_Avoid_: known limitation, TODO
Source: [docs/format/DICTIONARY.md](docs/format/DICTIONARY.md), [docs/agents/dispatch-recipes.md](docs/agents/dispatch-recipes.md)

**"Every number from a committed CSV" rule**:
The evidence rule that every figure in a note's prose must be a cell of, a
row count of, or arithmetic over a committed CSV or committed anchor CSV, with
a checker that prints the same numbers. Runtime JSONL and ad-hoc session
output are never the source of a prose figure.
_Avoid_: trust-me number, session-dir anchor
Source: [docs/agents/dispatch-recipes.md](docs/agents/dispatch-recipes.md)

**Exact solid**:
A STEP solid that passes the pre-registered metric: analytic or byte-decoded
B-spline faces only (never triangle faces), accepted by an independent
OpenCASCADE kernel as a valid solid, and faithful to the decoded mesh within
the metric's vertex and volume tolerances. It is the target of the exact-STEP
work; the closed triangle mesh it is built from is a mesh solid, not an exact
solid.
_Avoid_: watertight mesh, valid mesh
Source: [scripts/triage/exact_step_validate.py](scripts/triage/exact_step_validate.py), [docs/agents/archive/exact-step-coding-plan-2026-12-06.md](docs/agents/archive/exact-step-coding-plan-2026-12-06.md)

**Face group**:
The triangles of one decoded face together with their provenance lineage
(`record`, `record-merged`, `record-subsplit`, `segmented`), an optional
stored normal and the source marker/offset of the byte range they came from.
_Avoid_: patch, surface
Source: [src/catpart/brep/exact_types.py](src/catpart/brep/exact_types.py)

**Fail-closed**:
The policy that a step which cannot prove its result refuses with a named
cause instead of emitting a guess: the exact-solid exporter raises a metric
refusal class, shell closure returns the input unchanged when a step does not
validate, and the corpus runner structurally refuses forbidden paths.
_Avoid_: best effort, default fallback
Source: [src/catpart/brep/exact_solid.py](src/catpart/brep/exact_solid.py), [docs/evidence/2026-12-07-no-closed-shell.md](docs/evidence/2026-12-07-no-closed-shell.md)

**Feature**:
A framed spec-tree name matching the measured feature vocabulary (`Sketch`,
`Pad1`, `EdgeFillet`, …). The vocabulary and framing are confirmed; what each
feature type's record owns is not decoded.
_Avoid_: node, object
Source: [docs/format/parametric-records.md](docs/format/parametric-records.md), [docs/format/DICTIONARY.md](docs/format/DICTIONARY.md)

**Feature tree**:
The L1 name for the container-name table's record inventory — the file's
containers as an ordered list (name, parent_name, table_id, index, guid,
weight), emitted by `catpart-inspect` as `containers[]`. There is **no
instance hierarchy**: `parent_name` is a base-class annotation, not a
within-file parent pointer, so no tree field is emitted; CATIA's full
specification tree is the separate, partly-undecoded spec tree.
_Avoid_: specification tree
Source: [docs/format/container-table.md](docs/format/container-table.md), [docs/evidence/2026-11-08-container-tree.md](docs/evidence/2026-11-08-container-tree.md)

**Fidelity**:
The property that the Port's decode output is identical to the Python
reference's over the Corpus (mesh + JSON); measured locally on the corpus
machine, never in CI.
_Avoid_: parity, equivalence
Source: [docs/adr/0004-terminal-state-web-viewer.md](docs/adr/0004-terminal-state-web-viewer.md), [docs/adr/0003-local-fitness-gh-pages.md](docs/adr/0003-local-fitness-gh-pages.md)

**Fit-aware tolerance**:
An acceptance bound composed from measured precision instead of a fixed
absolute epsilon: the declared surface-fit envelope (`max_mm`), the float64
arithmetic floor at the vertex magnitude, and one float32 ULP of the decoded
input. A scale-aware *displacement* allowance was A/B tested and changed zero
outcomes, so the fixed 2e-3 mm displacement limit stays.
_Avoid_: relaxed tolerance, epsilon bump
Source: [docs/evidence/2026-12-07-corner-refit-root-cause.md](docs/evidence/2026-12-07-corner-refit-root-cause.md), [src/catpart/brep/exact_solid.py](src/catpart/brep/exact_solid.py)

**Fitness**:
One headline scalar per capability level (L1-L3) that an agent session tries
to increase; components are reported alongside but never collapsed into the
headline.
_Avoid_: score, scorecard
Source: [docs/adr/0001-fitness-protocol.md](docs/adr/0001-fitness-protocol.md), [src/catpart/fitness/runner.py](src/catpart/fitness/runner.py)

**Fitness history**:
The committed append-only record of every measured run — accepted or
rejected — that lets any session or CI run see the trend and the cost of
failed attempts.
_Avoid_: changelog, log
Source: [fitness/history.jsonl](fitness/history.jsonl), [docs/adr/0003-local-fitness-gh-pages.md](docs/adr/0003-local-fitness-gh-pages.md)

**Held-out split**:
The disjoint subset of the Corpus used only to verify increments; its
Fitness is reported but never climbed.
_Avoid_: test set, validation set
Source: [docs/adr/0001-fitness-protocol.md](docs/adr/0001-fitness-protocol.md), [manifests/corpus-manifest.csv](manifests/corpus-manifest.csv)

**Held-out v1**:
The first held-out partition, reserved for the final wave run only. It is
never read during design, fitting or debugging.
_Avoid_: validation set
Source: [docs/agents/archive/exact-step-coding-plan-2026-12-06.md](docs/agents/archive/exact-step-coding-plan-2026-12-06.md)

**Held-out v2**:
The second held-out partition. It is forbidden: it is never opened, and the
runner refuses its paths structurally.
_Avoid_: extra test set
Source: [docs/agents/archive/exact-step-coding-plan-2026-12-06.md](docs/agents/archive/exact-step-coding-plan-2026-12-06.md)

**Issue #83 acceptance**:
The CATIA-fidelity acceptance for the exact-STEP work: more than 50% of the
oracle faces matched in at least 5 of the 9 TR-1700 reference STEPs. The
measured verdict is **NOT MET**: 0 of the 9 STEPs cross 50%.
_Avoid_: fidelity pass
Source: [docs/evidence/2026-12-07-issue83-verdict.md](docs/evidence/2026-12-07-issue83-verdict.md), [docs/agents/archive/exact-step-coding-plan-2026-12-06.md](docs/agents/archive/exact-step-coding-plan-2026-12-06.md)

**Known unknowns**:
The explicitly recorded `unknown` entries and open fields of the format
dictionary (for example `unit_system`, `unnamed_stream_bulk`,
`tail_open_fields`) kept so future work does not re-discover them. They are
gaps, not decodes.
_Avoid_: TODO list
Source: [docs/format/DICTIONARY.md](docs/format/DICTIONARY.md)

**L2 coverage field**:
The reported, never-gated companion of the L2 rate: per exported part, the
emitted triangle area over the squared diagonal of the part's pool envelope
(`area_density`) and the used-vertex fraction; per split, the sum of the
densities of the L2-pass parts. It is a proxy with no ground truth. It shows
surface added to parts that already pass, and no scalar or no-regret input
reads it.
_Avoid_: fidelity (that is port identity), L3 coverage
Source: [src/catpart/fitness/coverage.py](src/catpart/fitness/coverage.py), [docs/evidence/2026-12-14-dyn-823-l2-coverage-field.md](docs/evidence/2026-12-14-dyn-823-l2-coverage-field.md)

**Mesh solid**:
The closed, manifold, oriented triangle mesh a shell is extracted from; its
signed volume is the reference for the metric's volume rule. A mesh solid is
not an exact solid: it carries triangle faces and no analytic surfaces.
_Avoid_: exact solid, B-rep
Source: [scripts/triage/exact_step_validate.py](scripts/triage/exact_step_validate.py), [docs/format/DICTIONARY.md](docs/format/DICTIONARY.md)

**Name dictionary**:
In dictionary-layout spec-tree files, the contiguous list of framed names that the record stream addresses with `32 <u32le index>` tokens. The reference is confirmed by the resolved Pad-like attribute runs and a median top-target lift of 30.86 over the uniform-index null.
_Avoid_: string table
Source: [docs/evidence/2026-12-07-spec-tree-graph.md](docs/evidence/2026-12-07-spec-tree-graph.md)

**No-regret rule**:
The acceptance rule for an increment: the change is kept only if the
headline rises on the Dev split and does not fall on the Held-out split.
Since #33 it aggregates both levels — accepted when no comparable split
regressed and at least one comparable level's Dev rose.
_Avoid_: acceptance test, gate
Source: [docs/adr/0001-fitness-protocol.md](docs/adr/0001-fitness-protocol.md), [src/catpart/fitness/runner.py](src/catpart/fitness/runner.py)

**Oracle matcher**:
The face-to-face and solid-to-solid matcher between the CATIA STEP oracle and
our exported exact solids (`scripts/triage/step_oracle_fidelity.py`), covering
per-instance W9 poses, optimal Hungarian solid pairing, count gates, tolerance
bands and half-cylinder equivalence. It reports matched faces, complete
solids and volume error; it does not retune the tolerances to improve a
verdict.
_Avoid_: comparator, diff
Source: [scripts/triage/step_oracle_fidelity.py](scripts/triage/step_oracle_fidelity.py), [docs/evidence/2026-12-07-oracle-matcher-hardening.md](docs/evidence/2026-12-07-oracle-matcher-hardening.md)

**Parameter**:
A framed spec-tree name followed by an `e6` tag and an 8-byte little-endian
float64 value. The value slot is confirmed (endianness control, bbox check,
revision pairs) but the surrounding record skeleton is candidate and no unit
is stored; the angle unit is degrees by measurement with one ambiguous record.
_Avoid_: attribute, property
Source: [docs/format/parametric-records.md](docs/format/parametric-records.md), [docs/evidence/2026-12-07-spec-tree-value-oracle.md](docs/evidence/2026-12-07-spec-tree-value-oracle.md)

**Planar cap**:
An opt-in shell-closure step that closes a single planar boundary loop by an ear-clipped cap using only the loop's vertices. It is off in the production default because a cap adds surface the decoded bytes did not carry: of the 99 parts it closed topologically, only 6 became exact and 78 failed the volume rule.
_Avoid_: lid, patch
Source: [docs/evidence/2026-12-07-no-closed-shell.md](docs/evidence/2026-12-07-no-closed-shell.md), [src/catpart/brep/shell_closure.py](src/catpart/brep/shell_closure.py)

**Pointer definition / reference**:
The role split of the repeated spec-tree record `80 <u16 object> <u16 attr>`: a *definition* is the first occurrence of an id starting at a framed name's end (the name owns the id), and every later occurrence of a defined id is a *reference*. The split is confirmed; the id space is not a 1:1 object namespace and no feature-to-feature edge results.
_Avoid_: object id, parent link
Source: [docs/evidence/2026-12-07-spec-tree-graph.md](docs/evidence/2026-12-07-spec-tree-graph.md)

**Port**:
The Rust→WASM implementation of the decode pipeline. The Python package stays
the reference implementation and the fitness seam.
_Avoid_: rewrite, translation
Source: [docs/adr/0004-terminal-state-web-viewer.md](docs/adr/0004-terminal-state-web-viewer.md), [docs/adr/0002-python-first-parser.md](docs/adr/0002-python-first-parser.md)

**Pre-registered OCCT exact-STEP metric**:
The three-rule metric fixed before any run: (1) lexical/provenance-only faces
with analytic or decoded B-spline surfaces and a provenance name, never
triangle faces; (2) independent OpenCASCADE validity — the STEP reads, roots
transfer, exactly one exterior solid (or `BREP_WITH_VOIDS` with cavities),
`BRepCheck_Analyzer` valid, zero free edges and positive volume; (3) fidelity
to the bytes — every tessellation vertex within 1e-3 mm of the solid's faces
and volume within 1e-6 relative for planar solids or the declared chord bound
for curved ones. Exporter support is not metric eligibility:
`SURFACE_OF_REVOLUTION` is emittable but absent from the §1 surface list, and
`B_SPLINE_SURFACE_WITH_KNOTS` counts only with `decoded` provenance.
_Avoid_: STEP success, OCCT pass
Source: [scripts/triage/exact_step_validate.py](scripts/triage/exact_step_validate.py), [docs/agents/archive/exact-step-coding-plan-2026-12-06.md](docs/agents/archive/exact-step-coding-plan-2026-12-06.md)

**Product instance**:
One occurrence of a component part in an assembly, declared by
`_InstanceName`/`_PartNumber` pool strings and enumerated by the W9 walk as
placed, identity or undecodable. Every declared name is classified, none is
silently dropped; undecodable ones stay undecodable by the anti-masking
invariant.
_Avoid_: occurrence, reference
Source: [docs/format/DICTIONARY.md](docs/format/DICTIONARY.md), [docs/evidence/2026-12-07-spec-tree-product-vocab.md](docs/evidence/2026-12-07-spec-tree-product-vocab.md)

**Refine face groups**:
The production fitting pass over decoded face groups: planes, then cylinders,
then a record sub-split of groups that fit neither, then cone, sphere and ring
torus, and finally co-surface merging. It partitions groups and never drops or
moves triangles.
_Avoid_: meshing, smoothing
Source: [src/catpart/brep/surface_fit.py](src/catpart/brep/surface_fit.py)

**Revision pair**:
Two saved revisions of the same CATIA file (same repo/path in the git harvest,
or the same copy-stripped basename in the corpus), used as a free
before/after experiment because CATIA is not available for controlled A/B
edits.
_Avoid_: version, duplicate
Source: [docs/evidence/2026-12-06-git-revisions.md](docs/evidence/2026-12-06-git-revisions.md), [docs/evidence/2026-12-06-version-pairs.md](docs/evidence/2026-12-06-version-pairs.md)

**Round-trip rate**:
The reported, never-gated share of a split's files that `catpart-rewrite`
gives back byte for byte (same sha256). It says how many files the documented
spans cover end to end, not how much is decoded: most bytes are copied as
opaque spans. No scalar or no-regret input reads it.
_Avoid_: decode rate, edit support
Source: [src/catpart/fitness/roundtrip.py](src/catpart/fitness/roundtrip.py), [docs/evidence/2026-12-13-n520-rewrite-roundtrip.md](docs/evidence/2026-12-13-n520-rewrite-roundtrip.md)

**Shell closure**:
The fail-closed sequence that turns an open triangle shell into a closed one:
orientation unification, boundary weld, T-junction resolution and (opt-in)
planar caps. Each step is manifold-validated and reverts whole clusters rather
than emit a bad topology.
_Avoid_: watertightening, hole filling
Source: [src/catpart/brep/shell_closure.py](src/catpart/brep/shell_closure.py), [docs/evidence/2026-12-07-no-closed-shell.md](docs/evidence/2026-12-07-no-closed-shell.md)

**Sheet body**:
An open surface body with no weldable/T-junction seam and no single planar
cap; it is honestly not a solid and stays a structural negative
(`sheet-body-not-solid`). Inventing triangles to close it is not allowed.
_Avoid_: open solid, thin solid
Source: [docs/evidence/2026-12-07-no-closed-shell.md](docs/evidence/2026-12-07-no-closed-shell.md)

**Spec tree**:
The specification tree carried in the parametric stream of parts and products: framed names, records, parameter values and id tokens. The names, the two layouts and the dictionary references are decoded; the parent/child feature dependency graph is still a documented negative.
_Avoid_: feature tree (for this stream)
Source: [docs/format/parametric-records.md](docs/format/parametric-records.md), [docs/evidence/2026-12-07-spec-tree-graph.md](docs/evidence/2026-12-07-spec-tree-graph.md)

**Structure pool pairing law**:
The deterministic sequence mapping component `PartNumber` strings to
`InstanceName` strings from the `fe 7c 02` framed structure pool records.
_Avoid_: heuristic pairing, name guessing
Source: [docs/format/DICTIONARY.md](docs/format/DICTIONARY.md)

**Surface family**:
The classification of a face group by the simplest surface that reproduces
every unique vertex within 1e-3 mm, in Occam order: plane, cylinder, cone,
sphere, torus, revolution, B-spline, or `none` when no family fits. A label is
ambiguous when a second family also reaches 1e-3 mm within 2× of the best
residual, so the counts for complex families are lower bounds.
_Avoid_: surface type guess
Source: [docs/evidence/2026-12-07-unfitted-faces-taxonomy.md](docs/evidence/2026-12-07-unfitted-faces-taxonomy.md)

**TR-1700**:
The nine CATIA STEP exports of the TR-1700 submarine snapshot used as the native-CATIA fidelity oracle (20,694 solids and 442,668 faces). It is a local runtime snapshot, never committed; its per-export units and cylinder conventions are recorded rather than trusted.
_Avoid_: test model, ground truth file
Source: [docs/evidence/2026-12-06-catia-step-oracle-ceiling.md](docs/evidence/2026-12-06-catia-step-oracle-ceiling.md)

**Trailer**:
The structure terminating a file with `CB__END\0`, carrying size-like
fields.
_Avoid_: footer
Source: [docs/format/trailer.md](docs/format/trailer.md)

**Version diff**:
The structure-by-structure byte diff between two revisions of a file: each differing region is attributed (header, container table, named container, geometry store, feature-tree stream, tail catalog, trailer) and each change classified (`byte-change`, `counter-id-like`, `float64-change`, `insertion`, `deletion`, `string-change`, `timestamp-like`).
_Avoid_: git diff, changelog
Source: [docs/evidence/2026-12-06-version-pairs.md](docs/evidence/2026-12-06-version-pairs.md)

**Version marker**:
The embedded plaintext CNEXTINFOS string stating the exact release and
service pack that wrote the file.
_Avoid_: header version
Source: [docs/format/header.md](docs/format/header.md), [docs/format/DICTIONARY.md](docs/format/DICTIONARY.md)

**Viewer**:
The web application that parses and renders CATIA V5 files entirely
client-side (the Port plus a render layer), hosted static on gh-pages.
_Avoid_: web app, frontend
Source: [docs/adr/0004-terminal-state-web-viewer.md](docs/adr/0004-terminal-state-web-viewer.md)

**Virtual file catalog**:
The client-side in-memory catalog built during folder, zip, or multi-file
ingestion, enabling case-normalized stem resolution matching `.CATProduct`
component declarations to uploaded `.CATPart` files.
_Avoid_: file system cache, upload buffer
Source: [site/viewer/catalog.js](site/viewer/catalog.js), [docs/specs/phase6-assembly-viewer-spec.md](docs/specs/phase6-assembly-viewer-spec.md)

**W9 pose**:
The per-product-instance placement from the W9 assembly walk (rotation,
translation and unit scale), inverted to map a placed CATIA oracle solid back
into its part frame. Products without a walk pose keep the declared unit with
an explicitly labelled identity pose, never a silent one.
_Avoid_: transform, matrix
Source: [docs/evidence/2026-12-07-oracle-matcher-hardening.md](docs/evidence/2026-12-07-oracle-matcher-hardening.md), [docs/evidence/2026-12-07-issue83-verdict.md](docs/evidence/2026-12-07-issue83-verdict.md)
