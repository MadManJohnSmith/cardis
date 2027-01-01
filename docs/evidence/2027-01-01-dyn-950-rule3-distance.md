---
sources:
  - docs/evidence/data/dyn-950-rule3-distance.csv
---

# dyn-950: Rule 3 vertex distance on stored solids (2027-01-01)

Dev only. No tolerance, gate or validator change. Not an official figure.

## Question

Why do the parts that pass the volume test fail the vertex distance (the
`distance-only` class of dyn-943, 29 parts, plus `2eddd5c7f8cc`), and which of
them can the writer turn into `exact_ok`?

## How

The 30 parts were downloaded from their manifest `source_url` into an empty
directory and checked against their hashes; only two of them were in the local
corpus. Base is `main` at `29eb7ff7`. Both sides ran through
`exact_step_corpus_run.py` with OCCT, with `--validator-timeout-s 900`: with
the default 60 s, parts timed out on this loaded machine on both sides. The
distance was then located vertex by vertex with OCCT, and the stored forms of
each edge were compared with the mesh.

## Causes

**1. The wrong form of a tolerant edge.** A curve has one form on each face. On
these parts they part by up to 0.009 mm, where a NURBS patch meets a cylinder.
Along those edges the mesh follows the first form, the one that has the
parameter of the curve. The writer took the simplest form, often a parameter
line of the patch. It now takes the simplest one only when it stays within
Rule 3 of the first. On `006395786be0` this alone took the vertices out of
tolerance from 405 to 2.

**2. A vertex whose edges end apart.** The vertex went to the middle of the
ends. It now goes to the end that the chosen forms of most of its edges share,
and with none, to the one point where every edge has a form that ends.

Both rules read only the store. Neither takes a point from the mesh.

## Result

Of the 30 parts, **19 went from `validation_failed` to `exact_ok`**. None was
`exact_ok` on the base.

| Parts left | Max distance on head, mm | Cause |
|---|---|---|
| `059d871a5f0b`, `256e0fd42800`, `a199326ccae2` | 0.0029 to 0.0032 | float32 mesh far from the origin, below |
| `006395786be0`, `3fe33236959e` | 0.0012 | a vertex where the stored ends disagree |
| `5a1aadd6757d`, `802a113eb42b`, `6833358e2f84`, `90487e0d06f8` | 0.0014 | not located vertex by vertex |
| `3e322eab99c6` | 0.0019 | not located vertex by vertex |
| `2eddd5c7f8cc` | 0.0011 | two vertices at trimmed edges; the change does not move it |

**The three B31CAADoc parts cannot pass with this mesh.** They lie more than a
hundred metres from the origin, and every coordinate of their vertices is a
float32. At that distance two float32 values are 0.0078 mm apart, so rounding
alone can put a vertex 0.0039 mm from its surface, above the 0.001 mm of Rule 3.

The other eight were left after two attempts on the vertex cause.

## No-regret

The local corpus has 527 of the 1,071 parts of the exact list of wave AN
(`claude-an-exact-ok1071-907174f.csv` on `wave/claude-an`); **544 are missing**.

- 482 of the 527 get the same text from the stored writer before and after the
  change, or none from both. This was read from the writer itself, before
  wave AN was merged, which changed only `_volume_tolerance` and an import in
  that file.
- The other 45 ran through the runner on both sides: 44 are `exact_ok` on both,
  and `a380a2c5ed10` fails on both (the false exact that wave AN dropped).
- In all, 99 parts ran on both sides (the 30, and every local Dev part whose
  stored text differs): 19 gained, **0 lost**.

The CSV has one row for each local Dev part and each of the 30, with the result
of the text comparison and, for the 99, both runs.

## Limits

- `b4367e2d05b1`, the open regression on `main`, is not measured: it is not in
  the local corpus, and the download no longer matches its hash.
- The text comparison did not finish on 6 parts and raised an export error on 8;
  none of the 14 is in the exact list.
- The all-exact-Dev A/B is still to run.
- The Rust and WASM port has no stored-solid writer, so nothing changes there.
