---
sources:
  - docs/evidence/data/dyn-943-rule3-volume.csv
---

# dyn-943: Rule 3 volume failures that are not loose sheets (2026-12-31)

Dev only. No tolerance or validator change.

## Question

Which Dev parts that fail Rule 3 for a reason other than loose open sheets can
the writer turn into `exact_ok`?

## How

The parts are the Rule 3 refusals of `dyn939-dev-parts.csv` with a valid solid,
and six parts reported as failing on 2026-12-31. One of the refusals was not
measured (the download did not match its manifest hash). Each part ran through
`exact_step_corpus_run.py` with OCCT, on `main` at `24499c91`, where Rule 3
volume counts closed shells only, and on that `main` with the fix. The same
comparison covers every other local Dev part where the new code can act: a
stored face with own sign -1, or an edge that reaches the chord test. The CSV
has one row per compared part; `in_rule3_list` marks the Rule 3 set.

## Result

**One part gained (`36c8ae72adc2`), none lost**, over 94 compared parts.

Of the 72 parts in the Rule 3 set, on `main`:

- 23 were already `exact_ok`, the six reported ones among them. The one-part
  command `exact_step_emitter.py --validate` judges curved solids at 1e-4, not
  at the chord tolerance that the export declares, so it reports such parts as
  volume failures.
- 16 have open mesh components (`open-sheets`).
- 29 pass the volume test and fail the vertex distance (`distance-only`).
- 2 fail both (`5bd16caf5198`, `94f3a5d856bd`): not investigated.
- `dd213a2eb240` has no usable volume figure, and its mesh has edges of more
  than two triangles.
- 1 is the gain.

## Cause 1: the face sense of a stored solid (the gain)

`stored_solid.py` multiplied the face's own sign into the `ADVANCED_FACE`
sense. The store reads loops the same way whatever that sign, so for a face with
own sign -1 the loop and the sense contradicted each other. OpenCASCADE repairs
this on a plane or a cylinder. On a torus both sides of a loop are bounded, and
it takes the rest of the tube: six fillets of `36c8ae72adc2` had about 7,200 mm2
too much area and the volume was 41 % high. The vertex test cannot see it,
because the wrong face still passes through the vertices.

The sense now comes from the shell alone. Checked against the mesh normals on
the 53 Dev parts where the stored writer emitted planes, cylinders or tori in
the probe: of the 28 that have faces of both own signs, the old rule gave a
consistent shell on 0 and the new one on 23. The probe did not finish on 56 of
the 739 local Dev parts.

## Cause 2: an ellipse that misses its vertices (no gain)

Where a plane barely cuts a cylinder, the edge is a very long, thin ellipse. If
its vertices miss it and the spline through the chain cannot be projected, the
builder kept the ellipse. A reader then trimmed it the long way round:
`2fb5b092857f` had a volume of 1.79 mm3 instead of 3.22 mm3 on `16be9385`. A
chord inside the fit envelope of the two faces is written now. On `24499c91` the
part is `exact_ok` with and without this change, by a later route of the
emitter; the builder itself still kept the ellipse there.

The same part was written with a short spline on the code of `dyn-939`. The
projection stalls since `728b85b2` added tangent damping. That damping also
changes where some successful projections land (z = 0.10 against 0.018 mm
here); its own tests depend on it, so it was not touched.

## Limits

- 31 of 739 local Dev parts did not finish the trigger probe within 120 s, and
  Dev parts that are not on this machine and not in the Rule 3 set were not
  run. The all-Dev A/B is still to run.
- A part counts as `open-sheets` if any mesh component is open. For
  `45ee97344137`, `545707b9871a` and `75756ce67e47` the open component is large
  and may not be a loose sheet.
- The stored writer still writes most shells inside out against the mesh, and
  OpenCASCADE turns them. Another reader might not. This change does not alter
  that.
