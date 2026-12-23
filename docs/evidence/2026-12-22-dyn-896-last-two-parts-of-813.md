---
sources:
  - docs/evidence/data/dyn-896-last-two-parts.csv
---
# dyn-896: the last two parts of #813, one torus head and one unread B-rep stream (2026-12-22)

Issue #1197, child of #813. [dyn-842](2026-12-15-dyn-842-no-e5-topology-verdicts.md)
left four parts `open`. Two of them pass L2 now, `314092359a7c` and `989d0dbbdf54`
([L2 on all Dev](data/ab-e27f415-943c943-all-dev.csv)). This note is about the other two:
`NewScrew` (`89fad3db7102`) and `cachete_soporte_mirror` (`8497f19a04c4`).

## Question

Where is the shape of each part, and can the exporter read it?

## Result

- **`NewScrew` passes L2.** Two of its faces name a torus record, and the reader now takes them.
- **`cachete_soporte_mirror` still fails, but its shape is in the file.** The faces are in
  `CATPrtCont`, in length-framed records that no route reads. `CGMGeom` has no geometry.
  This is a negative for #1197, and the reader is proposed as an issue of its own.

<!-- dyn-896:result-table:begin (written by the builder from the CSV; do not edit) -->
| part | sha12 | measure | value |
|---|---|---|---:|
| NewScrew | 89fad3db7102 | faces of the body | 6 |
| NewScrew | 89fad3db7102 | faces on the torus | 2 |
| NewScrew | 89fad3db7102 | vertices | 169 |
| NewScrew | 89fad3db7102 | triangles | 334 |
| NewScrew | 89fad3db7102 | closed and manifold | true |
| NewScrew | 89fad3db7102 | L2 | pass |
| NewScrew | 89fad3db7102 | display points on the head | 8 |
| NewScrew | 89fad3db7102 | farthest of them from the torus (mm) | 5.3e-06 |
| cachete_soporte_mirror | 8497f19a04c4 | bytes | 1039244 |
| cachete_soporte_mirror | 8497f19a04c4 | bytes of CGMGeom | 74527 |
| cachete_soporte_mirror | 8497f19a04c4 | framed records in CGMGeom | 0 |
| cachete_soporte_mirror | 8497f19a04c4 | bytes of CATPrtCont | 919856 |
| cachete_soporte_mirror | 8497f19a04c4 | framed records in CATPrtCont | 14698 |
| cachete_soporte_mirror | 8497f19a04c4 | different record ids | 14698 |
| cachete_soporte_mirror | 8497f19a04c4 | faces | 615 |
| cachete_soporte_mirror | 8497f19a04c4 | faces with one surface and its loops | 615 |
| cachete_soporte_mirror | 8497f19a04c4 | loops | 692 |
| cachete_soporte_mirror | 8497f19a04c4 | edges | 1804 |
| cachete_soporte_mirror | 8497f19a04c4 | vertices | 1187 |
| cachete_soporte_mirror | 8497f19a04c4 | reference lists of these four classes that do not parse | 0 |
| cachete_soporte_mirror | 8497f19a04c4 | references of these four classes | 19386 |
| cachete_soporte_mirror | 8497f19a04c4 | references that name a record | 19386 |
| cachete_soporte_mirror | 8497f19a04c4 | faces on a plane | 380 |
| cachete_soporte_mirror | 8497f19a04c4 | faces on a cylinder | 98 |
| cachete_soporte_mirror | 8497f19a04c4 | faces on another surface | 137 |
| cachete_soporte_mirror | 8497f19a04c4 | plane records that the E5 plane law reads | 304/304 |
| cachete_soporte_mirror | 8497f19a04c4 | cylinder records that the E5 cylinder law reads | 111/111 |
<!-- dyn-896:result-table:end -->

The rows of the second part were measured on Gallifrey, on the file of the manifest. The
public file of today (`ddce38267168`) is another version, and the same laws hold there.

## The torus face

`NewScrew` is a bolt. Its head is a dome of two faces on one `0xcc` record, with the
[N-251](2026-12-13-n251-torus-0xcc.md) layout. The minor radius is larger than the major
one, so the tube crosses the axis, and the crossing is the top of the dome.

Each face has one loop of three edges:

- **Rim:** a `0x96` line of constant `v`, paired with the `0x97` arc of the ring plane. The
  parameter records key the arc, so the arc gives the points. Both halves of the rim share
  the native range of the torus form, so that range is never used.
- **Two meridians:** `0x96` lines of constant `u`, keyed by their own torus form. Their
  values run downward, from the rim to the pole.

The rows of the meridians and the columns of the rim give a grid. Its inner points are on
the torus. These give no mesh: a rim that leaves the torus or turns more than once, a loop
with other edges, and meridians that leave the outer side of the tube, turn back or do not
meet at the pole. The limit is the one that the arc of a cylinder has
today, 1e-6 of the radius and at least 1e-6 mm. No tolerance changes.

**Check against the file.** The part also stores display points. The builder compares those of the
head with the torus record. They are not an input of the reader.

## The framed stream

The [bulk-stream note](2026-11-19-bulk-stream.md) framed these records and gave no meaning
to their classes. This part shows more:

- The token after the length is the id of the record, and no id repeats.
- The reference lists are the ones of the E5 dialect, where three bits of a tag say which
  bytes of the id follow. The builder reads all seven forms, and `e5_planar` five of them.
- A face (`0x5f`) names a surface and its loops, a loop (`0x62`) names p-curves and edges,
  an edge (`0x5e`) names a curve, two vertices and two parameter records.
- Plane (`0x27`) and cylinder (`0x28`) records have the bytes of the E5 `0xc8` and `0xc9`
  records, and the E5 laws read every one of them.

So the stream looks like the E5 body graph with other class numbers. The trailers of its loops and
parameter records are different, and the E5 reader decodes none of its faces as it is.

**What the scan can miss.** It is `probe_bulk_stream.clusters` over the whole container. It
counts a run of three records or more, one right after the other, each with a payload of at
most 1 MiB. So the zero of `CGMGeom` says nothing about a record alone, or a pair.
`tests/test_issue813_last_two_parts.py` plants records in `CGMGeom` and finds them, up to
that length.

## Reproduce

```sh
python scripts/triage/build_issue813_last_two_parts.py --measure NewScrew.CATPart cachete_soporte_mirror.CATPart
python scripts/triage/build_issue813_last_two_parts.py --check
```

`tests/test_e5_torus_cap.py` has a synthetic bolt with this layout: its points are on the
torus, its volume is the one of the solid, and a rim or a meridian out of place gives no mesh.
`scripts/fidelity_run.py --fixtures` compares the same bolt with the Rust port. No row of the
CSV holds that result; `tests/test_port_fidelity.py` runs it in CI.

## What this does NOT show

- That other parts gain. The L2 comparison on all Dev is in the pull request.
- A torus face with other edges: a band, a patch, or a face with a hole.
- An exact STEP of `NewScrew`. The writer refuses a torus that crosses its axis.
- That the framed records of other parts have ids. In some small parts the token is one byte
  and repeats.
- Whether the body of `cachete_soporte_mirror` is closed.
- That each face turns the right way by itself. The decoder turns whole faces until the shell
  agrees, as it does for the other surfaces, and nothing compares them with the torus normal.

## Reopen criterion (ADR-0008)

- **Torus:** a Dev part whose body stops at a torus face with another loop.
- **`cachete_soporte_mirror`:** a reader of the framed faces. The part is its first target.

## Sources

- `docs/evidence/data/dyn-896-last-two-parts.csv`, written by
  `scripts/triage/build_issue813_last_two_parts.py --measure`
- `docs/evidence/2026-12-13-n251-torus-0xcc.md`
- `docs/evidence/2026-11-19-bulk-stream.md`
- `docs/evidence/2026-12-15-dyn-842-no-e5-topology-verdicts.md`
- `docs/evidence/data/ab-e27f415-943c943-all-dev.csv`, for the two parts that pass now
- Issues #1197, #813
