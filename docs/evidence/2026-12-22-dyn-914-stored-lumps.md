---
sources:
  - docs/evidence/data/dyn-914-lumps-parts.csv
  - docs/evidence/data/dyn-914-lumps-claims.csv
---
# dyn-914: the E5 store has a record for each lump, and it names closed shells (2026-12-22)

Issue #1232. It opens again the negative of
[dyn-854](2026-12-17-dyn-854-n308-top02-lump-grouping.md) for TOP-02 (#834).

## Question

Does the file store which shells make one solid, or is a lump only something that we derive
from the mesh? dyn-854 looked for a record that names two shells or more, or that appears once
per closed component of the mesh, and found none.

## Why dyn-854 did not see it

- It read the class of a record by its low byte. `0x201` and `0x01` were then one kind, and
  `0x20d` and `0x0d` too.
- It asked for a record with two shells or more. A solid without cavities has only one.
- It compared the counts with the final mesh. A file keeps the bodies of several steps of the
  model, so the counts do not have to agree.

## Method

`src/catpart/brep/stored_topology.py` reads the whole u16 class and follows the ids:

| class | record | what it holds |
|---|---|---|
| `0x1f4` | body | lumps, shells of a sheet, wires (`0x1f6`) or points (`0x20c`) |
| `0x20d` | lump | its cells, how many they are, and the number 3 |
| `0x201` | cell | the shells that close it, and nothing else |
| `0x208` | shell | its faces, how many they are, **its side**, one sense for each face, one more number |
| `0x200` | face | its surface, its loops, its own sense |
| `0x209` | loop | its edges, how many they are, one number, three numbers for each edge |

- **The side of a shell** is 1 or -1 when the shell closes a cell, and 3 when it is a sheet.
- **The sense of an edge in a loop** is the third of its three numbers.
- The pieces of the stream are joined first
  ([dyn-884](2026-12-22-dyn-884-stream-pieces.md)), because a record can go on in the next one.
- A lump with one record that is missing, or with a shell that is not closed, is not read.

`build_dyn914_lumps.py --measure` runs this on the Dev parts that are here with their own sha256.
The public file of the others changed or went away. Each law reads records of different classes,
and has a control that reads one thing wrong on purpose.

## Result

<!-- dyn-914:counts-table:begin (written by the builder from the CSV; do not edit) -->
| what | count |
|---|---:|
| Dev parts of the manifest | 1381 |
| not on this machine with their own sha256 | 62 |
| with E5 records | 901 |
| with a record id that repeats, not read | 1 |
| bodies | 29437 |
| bodies with two lumps or more | 302 |
| lumps | 4951 |
| lumps with two cells or more | 231 |
| cells of the lumps that read | 5333 |
| cells with a cavity | 6 |
| shells with side 1 or -1 | 5143 |
| shells with side 3, the sheets | 7910 |
| shells that do not read | 5 |
| edges of more than two faces of a shell | 14 |
<!-- dyn-914:counts-table:end -->

<!-- dyn-914:claims-table:begin (written by the builder from the CSV; do not edit) -->
| claim | parts | cases | hold | label | control | cases | hold |
|---|---:|---:|---:|---|---|---:|---:|
| `DYN914_files_read` | 1319 | 1381 | 1319 | fact | - | - | - |
| `DYN914_lump_read` | 817 | 4951 | 4948 | confirmed | - | - | - |
| `DYN914_shell_closed` | 817 | 5143 | 5143 | confirmed | shells with side 3 | 7910 | 5 |
| `DYN914_edge_sense` | 817 | 549544 | 549544 | confirmed | without the own sense of the face | 549544 | 338417 |
| `DYN914_wall_sense` | 76 | 2403 | 2403 | confirmed | the sense one place later | 2403 | 2147 |
| `DYN914_lump_connected` | 76 | 231 | 231 | confirmed | the lumps of one body | 302 | 0 |
| `DYN914_top02_presence` | 817 | 1319 | 817 | fact | - | - | - |
<!-- dyn-914:claims-table:end -->

- **Closed.** All shells with side 1 or -1 are closed: each edge has as many faces on one hand as
  on the other. The sheets are open but for 5 of them.
- **Sense.** The sense of an edge in its loop, times the sense of the face, times the sense of the
  face in the shell, is opposite in the two faces of every edge. Without the own sense of the
  face, the law fails in more than a third of them.
- **Wall.** Two cells of one lump meet at a face that both of them have, with one sense in each.
  Read one place later, some of these pairs have the same sense. This control is weak, because
  neighbours in the list often have equal senses.
- **Connected.** The cells of a lump always hang together by such faces. The lumps of one body
  never do. So a lump is one connected solid, and a body with two lumps is two separate solids.

**So TOP-02 is decoded**, with a reader in `src/`. The proposed row for `RESOLUTION_REGISTRY` cites
`DYN914_top02_presence`.

## Reproduce

```sh
python scripts/triage/build_dyn914_lumps.py --measure CORPUS_ROOT
python scripts/triage/build_dyn914_lumps.py --check
```

`tests/test_stored_topology.py` builds a cube, two cubes with a common wall and a cube with a
cavity, byte by byte, and breaks each law once.

## What this does NOT show

- **Which body is the final one.** A file keeps several, and this note does not choose.
- **That a lump agrees with the exported mesh.** The mesh of most parts comes from another store.
- What the side of a shell means beyond closed or sheet: 1 against -1 was not compared with
  the normals of the surfaces.
- The first two numbers of an edge in a loop, the numbers of a loop that follow, and the last one
  of a shell.
- The framed form of the same tree ([#1203](https://github.com/MadManJohnSmith/cardis/issues/1203)
  names its classes), and the parts with no E5 store.
- How many lumps are different. Many Dev parts are versions of the same model.
- Anything about held-out files. None was opened (ADR-0005).

## Reopen criterion (ADR-0008)

A shell with side 1 or -1 that is open, or a lump whose cells do not hang together, in a stream
that is whole.

## Sources

- `docs/evidence/data/dyn-914-lumps-parts.csv`
- `docs/evidence/data/dyn-914-lumps-claims.csv`
- `src/catpart/brep/stored_topology.py`
- `docs/evidence/2026-12-17-dyn-854-n308-top02-lump-grouping.md`
- `docs/evidence/2026-12-22-dyn-884-stream-pieces.md`
- Issues #1232, #834, #826
