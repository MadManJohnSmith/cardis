---
sources:
  - docs/evidence/data/dyn-883-seebody-face-chain.csv
  - docs/evidence/data/dyn-883-exact.csv
---
# dyn-883: the face records of a see-body node are one chain (2026-12-22)

Issue #1141.

## Question

What is the layout of a compact see-body node after its points, how many Dev
parts read all the faces that they declare, and what does that change in the
mesh and in the exact STEP file?

## Method and reproduce

The layout is in the docstring of `src/catpart/geometry/seebody_gp.py`. The
node says how many faces it has, right after its number of floats. The face
records start after the normals of the curved points and follow one another.
The 8 bytes of colour come after each record, not before it. The body of the
record is the same as in `CATSurfacicRep` (dyn-858), so both readers share it:
`src/catpart/geometry/face_record.py`.

`scripts/triage/build_dyn883_seebody_face_chain.py --corpus-root` reads the Dev
parts with this reader and with the one that it replaces, which is kept in
`scripts/triage/legacy_seebody_gp.py`. `--exact` takes two runs of
`exact_step_corpus_run.py` (OCP 8.0.1.1, 100 s per part), at `415d4ad0` and with
the change, on every part whose export changed. `--check` compares the table
with the CSVs and needs no corpus.

```sh
python scripts/triage/build_dyn883_seebody_face_chain.py --check
```

1,319 of the 1,381 Dev parts were read. The other 62 were not available on the
machine of this run: their source repositories store them in Git LFS, and the
download did not match the manifest. The review of the pull request (#1182) ran
the builder on all 1,381 parts and got the same 124 rows.

## Result

<!-- dyn-883:result-table:begin (written by the builder from the CSV; do not edit) -->
| | new reader | old reader |
|---|---|---|
| parts with a node | 124 |  |
| nodes | 149 |  |
| faces declared | 3131 |  |
| faces read | 3131 |  |
| faces in the mesh | 3130 | 2929 |
| triangles | 98560 | 75409 |
| parts exported by this route | 98 | 94 |
| of those, parts with no open edge | 90 | 28 |
| exact STEP, of the 74 parts whose export changed | 47 | 15 |
<!-- dyn-883:result-table:end -->

**Every declared face is read**, in the 124 parts that have a node. The old
reader found a record by the colour bytes before it. The first record of a node
has none, so its face was lost, and each other face got the colour of the one
before. No triangle of the old meshes is missing in the new ones (`old_lost`).

One face reads and is not in the mesh, in `4e6b486b9e25`. It would use one edge
for the third time, so the edge guard refuses it and the part stays `partial`.

8 parts of the route still have open edges. All their faces are read, so they
are open in the file, except for the refused face of `4e6b486b9e25`.

### L2

`4f0dcd4a52d2` exports a mesh now and did not before. No part that this run
read loses L2. These two results are not in the CSVs of this note: the all-Dev
A/B CSV of the pull request has them.

Three parts change their route: `4360727601d9`, `c98bce652d28` and
`d5fe542dd694`. They exported the planar body
(`docs/evidence/2026-12-11-e5-planar-body.md`) and now export the see-body mesh, because that route comes first and the old reader did not
read their nodes. Both meshes are closed and have the same box. The volumes
differ by less than 1% [derived: 5780.3 / 5835.5 for the largest one]. They were
measured by hand and are not in the CSVs.

### Exact STEP

Of the 74 parts whose export changed, 47 are exact now and 15 were before: 33
[derived: 47 - 15 + 1] are gained and 1 is lost. 31 of the gained ones refused
with `no-closed-shell`, because the lost face left the shell open.

The lost one is `002e03ea0325`. It has a second node with one face, a sheet
apart from the solid. The old reader lost that face, so the solid was compared
with a mesh that did not have it. The mesh has it now, the STEP file does not,
and Rule 3 fails. The mesh is right and the solid did not change.

## What this does NOT show

- The published rates do not move here. They move with the next full run
  (ADR-0001).
- An exact STEP run of the 62 parts that this machine lacks. None of them has a
  node.
- No Dev part has a `CATSurfacicRep` record with strips and fans together. The
  order of the count tables there is taken from the see-body records, where
  records with both read and end with their attribute.
- The nodes with an older head, in `d7e4a65dec9a`, `b6c0ff54d155`,
  `e767d1435b54`, `cb2686d6d215` and `314092359a7c`. All the floats follow the
  head at once, with no byte for their layout, and their faces are not decoded.
  Neither reader takes them for nodes, so they are not in the table. These parts
  export a mesh by other routes.
- What the byte before the planar mark means (1 or 0xff), and whether the byte
  that is not 0xff in a `0xb0` colour is an opacity.
- Whether the see-body mesh or the planar body should come first. That is #1143.

## Reopen criterion (ADR-0008)

A part with a node that reads fewer faces than it declares, or a part whose
exact STEP is lost for another cause than a face that the old mesh did not have.

## Sources

- `docs/evidence/data/dyn-883-seebody-face-chain.csv` (generated)
- `docs/evidence/data/dyn-883-exact.csv` (generated)
- `scripts/triage/build_dyn883_seebody_face_chain.py`
- `docs/evidence/2026-12-21-dyn-858-face-gp-law.md`
- `docs/evidence/2026-11-24-seebody-compact-face-gp.md`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #1141
