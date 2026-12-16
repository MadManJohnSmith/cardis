---
sources:
  - docs/evidence/data/dyn-842-no-e5-topology-verdicts.csv
  - docs/evidence/data/dyn-842-sfd-createplate-nodes.csv
  - docs/evidence/data/dyn-842-plate-revision-pairs.csv
  - docs/evidence/data/dyn-842-plate-sibling-control.csv
---
# dyn-842: per-part verdicts for the 8 no-E5 parts with topology tokens only (2026-12-15)

Issue #816 (N-233), parent #813; map #798.

## Question

dyn-151 marked 8 `no-e5-geometry` Dev parts as `store-recuperable-con-evidencia`
on `04 04 fd ff` node records alone (strongest evidence `topology`: no pool
group, no vertex record, no bag-rep token). Do those node records carry
geometry the exporter misses? The issue asks to start with `3b9452edecb4`
(`CAASfdCreatePlate`, 506 node records), map its nodes, and test whether
`CAASddCreatePlate` (`01bd888df54c`, 2 nodes) is the same model before or
after a feature (the ADR-0010 revision-pair idea). Deliverable: one verdict
per part.

## Frame

The 8 rows of the #816 part list, all Dev rows of
`manifests/corpus-manifest.csv` with dyn-129 disposition `no-e5-geometry`,
dyn-151 `evidence_class = topology`, and dyn-810 owner #813 (the builder's
`--check` asserts all four). The revision-pair test also reads the 16 Dev
`CAASfd*` / `CAASdd*` use-case sample parts of the same sample sets
(among them `CAASfdEditPlate`, `149f191ecf64`, and `CAASddEditPlate`,
`50c37f72816f`). No held-out file was opened (ADR-0005). The local corpus
held 1,744 of 1,751 Dev files (the 7 missing are `.CATProduct`; all 1,381
CATParts are present); every figure here is a local measurement at
`main @ 0481f11` and does not replace the owner's fitness run (ADR-0003).

## Method and reproduce

`scripts/triage/build_dyn842_no_e5_topology_verdicts.py --scan` reads each
part (sha-verified) and:

* walks every `04 04 fd ff` node inside the same union of candidate store
  spans dyn-151 measured (shipped locator, self-named catalog tails, outer
  wrapper); a node's payload runs to the next magic or the span end. The
  re-measured count equals dyn-151's `node_records` on all 8 parts;
* classifies each node (first match wins): `vertex` (the `a5 d4 68 53`
  header or the f32 sag 0.2 in the first 80 payload bytes), `directory`
  (UTF-16LE `SceneGraph`), `list-walk-exact` / `list-template` /
  `list-other` (list token `ff ff 02 00 01`; the shipped table walk
  `composite.decode_node_points` is exact, or it is not and the payload is at
  most 100 B, the stage-13 template, or larger), `attribute` (no token, at
  most 60 B), `other`;
* counts the shipped facet records (`facets.scan_facets`) over the spans, the
  compact see-body face-record candidates (the three `seebody_gp` record
  regexes) in `CATSeeBodyCont`/`CATBRepModeContainer`, the `02 00 33 3x` GP
  tags (`33 32` is the face tag of the `0x51` record), whether the shipped
  `seebody_gp.scan_part` returns a mesh, and today's export triangles;
* for the revision pairs: the spec-tree name sets
  (`parametric.spec_tree.scan_spec_tree`), export triangles, L2 status in the
  dyn-129 frame (a part not in the 101-row census passes), and the multiset
  of lattice offsets of the template reps, and the spec-tree names that
  contain `Plate`;
* as a control for the pair test, each `CreatePlate` against every other
  Dev `CAASfd*` / `CAASdd*` sample part: spec-tree names shared, `Plate`
  names, and how many of the create part's aligned 64-byte chunks (at least
  24 distinct byte values, so no padding runs) occur verbatim in the other
  file.

The verdict is a judgement per part (`JUDGEMENT` in the builder); `--check`
holds each reason class to the measured columns it requires and rebuilds the
tables below from the committed CSVs, without the corpus.

```sh
PYTHONPATH=src python scripts/triage/build_dyn842_no_e5_topology_verdicts.py \
    --scan --corpus-root /path/to/corpus/root
python scripts/triage/build_dyn842_no_e5_topology_verdicts.py --check
```

## Result

<!-- dyn-842:result-table:begin (written by the builder from the CSVs; do not edit) -->
| sha12 | part | nodes | vertex / dir / list (exact, template, other) / attr / other | facet rec. | see-body face cand. | 33 32 / other 33 3x | dyn-822 shape | verdict | reason class |
|---|---|---|---|---|---|---|---|---|---|
| 01bd888df54c | `CAASddCreatePlate` | 2 | 0 / 1 / 0, 0, 0 / 1 / 0 | 0 | 0 | 0 / 0 | no | documented-negative | input-state |
| 05fe6c233d50 | `CAAV5V6ExtCombinedCurve` | 38 | 6 / 0 / 0, 12, 0 / 20 / 0 | 0 | 0 | 0 / 3 | no | documented-negative | no-face-carrier |
| 314092359a7c | `CAAMaiDumpToolPath123` | 4 | 1 / 0 / 0, 0, 0 / 2 / 1 | 0 | 8 | 0 / 0 | yes | open | seebody-variant |
| 3b9452edecb4 | `CAASfdCreatePlate` | 506 | 0 / 1 / 0, 248, 0 / 257 / 0 | 0 | 0 | 0 / 0 | no | documented-negative | input-state |
| 8497f19a04c4 | `cachete_soporte_mirror` | 4 | 0 / 1 / 0, 0, 0 / 3 / 0 | 0 | 0 | 0 / 0 | no | open | no-rep-in-store |
| 89fad3db7102 | `NewScrew` | 5 | 1 / 0 / 0, 0, 0 / 2 / 2 | 0 | 8 | 0 / 0 | yes | open | seebody-variant |
| 989d0dbbdf54 | `Part1` | 5 | 1 / 0 / 0, 0, 0 / 2 / 2 | 0 | 3 | 0 / 0 | no | open | seebody-variant |
| d6aa6e71a25e | `curva_ejemplo` | 14 | 1 / 0 / 0, 4, 0 / 8 / 1 | 0 | 0 | 0 / 0 | no | documented-negative | no-face-carrier |

| node class | bytes | nodes |
|---|---|---|
| directory | 16533 | 1 |
| list-template | 98 | 248 |
| attribute | 47 | 8 |
| attribute | 52 | 249 |

| node class | axis | nodes | min | max | steps |
|---|---|---|---|---|---|
| list-template | x | 199 | 1000 | 199000 | 1000 |
| list-template | y | 37 | -13300 | 12600 | 700, 1400 |
| list-template | z | 9 | 5000 | 45000 | 5000 |
| list-template | origin | 3 | 0 | 0 | 0 |

| before | after | relation | names before / after / shared | before-only names | triangles before / after | L2 before / after | lattice reps before / after / shared |
|---|---|---|---|---|---|---|---|
| 3b9452edecb4 `CAASfdCreatePlate` | 149f191ecf64 `CAASfdEditPlate` | create-vs-edit | 376 / 652 / 376 | - | 0 / 111153 | fail / pass | 248 / 249 / 248 |
| 01bd888df54c `CAASddCreatePlate` | 50c37f72816f `CAASddEditPlate` | create-vs-edit | 376 / 858 / 376 | - | 0 / 125073 | fail / pass | 0 / 0 / 0 |
| 01bd888df54c `CAASddCreatePlate` | 3b9452edecb4 `CAASfdCreatePlate` | sdd-create-vs-sfd-create | 376 / 376 / 370 | 009;CATSddDesignUnitExt;CATSddDesignUnitExtExtSFDUser;Design_Unit_009;HybridBody;SddDesignUnit | 0 / 0 | fail / fail | 0 / 248 / 0 |

| create part | siblings | holding all names | with a Plate name | names shared: EditPlate / others (min-max) | chunks shared: EditPlate / others (min-max) | most chunks shared |
|---|---|---|---|---|---|---|
| 3b9452edecb4 `CAASfdCreatePlate` | 16 | 1 | 15 | 376 / 367-374 of 376 | 1180 / 1040-1393 of 2375 | 01bd888df54c `CAASddCreatePlate` |
| 01bd888df54c `CAASddCreatePlate` | 16 | 1 | 15 | 376 / 364-374 of 376 | 1171 / 1001-1388 of 2334 | 3b9452edecb4 `CAASfdCreatePlate` |

| reason class | verdict | reopen criterion (CSV column `reopen_criterion`) |
|---|---|---|
| input-state | documented-negative | a plate or body feature found in the part's spec tree, or a face carrier in its bytes outside the probed spans; or the owner counts input-state parts in the L2 denominator differently (dyn-129 options) |
| no-face-carrier | documented-negative | a face carrier found outside the probed spans, or a 02 00 33 3x record shown to bound a face; the curve reps are display, not mesh (#818) |
| seebody-variant | open | a node law for this framing (P1g or count-first float count, xyz words right after the header) plus a record walk that closes byte-exact and gives a manifold mesh on 2 or more of the 3 parts, with a synthetic fixture and Rust parity |
| no-rep-in-store | open | a decode of the CGMGeom or CATXDocLinkCont bytes that yields a bounded face, or a tessellated rep found outside the dyn-151 spans |
<!-- dyn-842:result-table:end -->

**2 parts are documented negatives as use-case inputs with no plate yet
(`input-state`), 2 as parts
without a face carrier, and 4 stay open (3 with a see-body lead, 1 with no
rep in its store). No node record in the 8 parts walks under the shipped
list-node law, and none of the 8 has a facet record or a `33 32` face tag.**

### The 506 node records of `CAASfdCreatePlate` (`3b9452edecb4`)

The store is a scene graph of empty placed reps, not a mesh:

* 249 attribute nodes of 52 B are placements: `00 00 00 01 00`, five f32
  (`0`, `11.0`, then one translation on x, y or z), a u32 id, a
  `ff 03 01 00 00 ff 01 ...` tail.
* Each placement is followed by a rep node: 248 `list-template` nodes of
  98 B (list token, counts 86 / a running counter, a 16-byte zero block, the
  two unit vectors (0.7071, ±0.7071, 0) or their permutation, f32 15.0 and a
  `14 04 ff ff` record), repeating the placement's offset (every one of the 249
  placements is followed by a rep with the same offset). The 249th rep
  (y = 13300) is the node before the scene-graph directory; its payload runs
  into the directory bytes, so it is counted as `directory`.
* The rep offsets form a regular lattice (third table): x from 0 to 199,000
  in steps of 1,000, y from -13,300 to 13,300 in steps of 700, z from 0 to
  45,000 in steps of 5,000 (the 3 `origin` reps are the zero of each axis).
  This reads as the plane system of a Structure Functional Design grid; the
  spec tree names `ListOfPlaneSystems`. The stage-13 note already recorded this
  template recurring byte-identically across stores; it carries no
  coordinates beyond its offset, so it is a reference-element symbol, not a
  missed surface.
* 8 attribute nodes of 47 B are group nodes; 6 carry a centre and an extent
  that match the lattice (x centre 99,500 with 99,500; z centre 22,500 with
  22,500; y extent 13,300).

### The revision-pair test (ADR-0010)

`CAASddCreatePlate` is not the same model as `CAASfdCreatePlate` before or
after a feature: the two share 370 of 376 spec-tree names, but the 6 names
each side holds alone are the root design object (`SddDesignUnit` /
`Design_Unit_009` against `SfdSystem` / `FSystem_069`) and its extensions,
and the Sdd store has none of the 248 lattice reps.

Shared spec-tree names do not identify a model in this sample set. The
control (fifth table) reads each `CreatePlate` against the 16 other
`CAASfd*` / `CAASdd*` sample parts: every one holds 364 to 376 of its 376
names, so the whole set is built from one start part. The `EditPlate`
sibling is the only part that holds all 376, but the closest Member,
Stiffener and Connection samples lack only 2 of them, the root instance
(`FSystem_069` or `Design_Unit_009`) and its number. The
bytes do not single it out either: of the create part's 64-byte chunks the
`EditPlate` holds 1,180 of 2,375 (Sfd) and 1,171 of 2,334 (Sdd), inside the
range of the other siblings, and the part that shares the most chunks with
each create part is the other `CreatePlate`, which is not the same model.
So this note does not claim that a `CreatePlate` and its `EditPlate` are two
saves of one model.

What the files do show is that both `CreatePlate` parts hold no plate: no
spec-tree name of either contains `Plate`, while 15 of their 16 siblings
(every one but the other `CreatePlate`) hold 11 to 17 such names
(`SfdPlate`, `SfmPlatesSet`, `PlatesSet`, ...), the two `EditPlate` parts
14 each. Their stores carry no face carrier (first table), and both
`EditPlate` parts export a mesh and pass L2. The empty mesh of both create
parts is the correct reading, consistent with a CAA use case whose input
file has no plate yet (the plate is created at run time): verdict
`input-state`.

### The other 6 parts

* `CAAV5V6ExtCombinedCurve` (`05fe6c233d50`) and `curva_ejemplo`
  (`d6aa6e71a25e`): their vertex nodes carry no face tag (the first has 3
  `33 3x` tags, none of them `33 32`) and their list nodes are the stage-13
  point and axis templates. No face carrier: wireframe parts, routed
  to the wireframe detector (#818).
* `CAAMaiDumpToolPath123` (`314092359a7c`), `NewScrew` (`89fad3db7102`)
  and `Part1` (`989d0dbbdf54`): `CATSeeBodyCont` holds compact face-record
  candidates (8, 8 and 3) after a vertex node whose declared float count
  (count-first token, or a P1g count after the zero byte at payload+25)
  equals the clean f32 run that follows the header on all 3; but the shipped
  `seebody_gp` node walk accepts none of the 3 nodes (the words follow the
  header directly: no LCP table and write count, no `0x01` full-write
  marker, and on `NewScrew` no `a5 d4 68 53` signature), so no record is
  read. dyn-822 saw the plate and
  screw outlines in the first two. A trial reading of these nodes as direct
  xyz words still produced no accepted record (not committed), so the record
  framing differs too. Open, with the reopen criterion in the last table.
* `cachete_soporte_mirror` (`8497f19a04c4`): the located store holds a
  directory and 3 attribute nodes, no rep. Its CGMGeom container is
  74,527 B; whether that container holds a body is not measured here. Open.

### Decoder change

None. The see-body lead reproduces on 3 parts, but the node framing alone
does not yield a record walk, and no reading closed byte-exact here; under
the #816 rule a `src/` change needs a working decode on 2 or more parts with
a synthetic fixture in `tests/fixtures_gen.py` and Rust parity.

## What this does NOT show

* The node classes are byte-shape classes; the "reference-element symbol"
  and "SFD grid" readings are inferences from the lattice and the spec-tree
  names, not a decode of the template.
* `input-state` rests on the absence of any `Plate` name in the part's spec
  tree and of a face carrier in the probed bytes; it does not show that a
  `CreatePlate` and its `EditPlate` are saves of one model (the control
  shows the names are shared across the sample set and the chunks do not
  single the sibling out), and the spec tree was not decoded beyond names.
* Only the dyn-151 candidate spans, the see-body blocks and the whole-file
  GP tag scan were probed; CGMGeom and CATPrtCont bytes were not decoded.
* No metric moves: L2 changes only through an accepted fitness row (ADR-0001).

## Data

* `docs/evidence/data/dyn-842-no-e5-topology-verdicts.csv`: 8 part rows with
  the measured columns, the verdict, the reason and the reopen criterion.
* `docs/evidence/data/dyn-842-sfd-createplate-nodes.csv`: the 506 node
  records of `3b9452edecb4`.
* `docs/evidence/data/dyn-842-plate-revision-pairs.csv`: the 3 pair rows.
* `docs/evidence/data/dyn-842-plate-sibling-control.csv`: 32 rows, each
  `CreatePlate` against the 16 other sample parts.
