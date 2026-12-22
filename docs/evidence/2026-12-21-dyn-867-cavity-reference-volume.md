---
sources:
  - docs/evidence/data/dyn-867-cavity-parts.csv
  - docs/evidence/data/dyn-867-cavity-shells.csv
  - docs/evidence/data/dyn-867-cavity-summary.csv
  - docs/evidence/data/ab-c803031-26402b6-multishell-and-regression.csv
  - docs/evidence/data/ab-c803031-06de361-capped-inner.csv
---
# dyn-867: which inner shells are cavities (2026-12-21)

Issue #1166. Rule 3 compares the volume of the exact solid with a reference
volume from the mesh. For a part with a closed shell inside another one the two
did not agree: the STEP subtracted the inner shell and the reference added it.

## Question

Which closed shells of the Dev parts lie inside another closed shell, and does
the file say if each one is a cavity or a body of its own?

## Method and reproduce

`scripts/triage/dyn_867_cavity_census.py` decodes each Dev part and splits the
mesh into connected shells with the winding that the file stores. A closed shell
wound outward has a positive signed volume. Then it runs `close_shells` and
`extract_closed_components`, as the exact emitter does, and writes one row for
each part that has more than one closed shell.

```sh
PYTHONPATH=src python scripts/triage/dyn_867_cavity_census.py          # needs the corpus
PYTHONPATH=src python scripts/triage/dyn_867_cavity_census.py --check
```

## Result

Of 1,381 Dev parts, 1,360 decode and 153 have more than one closed shell. 5 of
them have a closed shell inside another one, 28 inner shells in total:

| sha12 | inner shells stored inward | inner shells stored outward | reference, all outward (mm³) | reference, file winding (mm³) |
|---|---|---|---|---|
| 02ff71f5b7a3 | 0 | 3 | 35859.5458626 | 35859.5458626 |
| 4902c6507a31 | 0 | 1 | 211278262.938 | 211278262.938 |
| 5f63b708f124 | 0 | 10 | 35244.989371 | 35244.989371 |
| 995383c2e6aa | 4 | 0 | 13335.3800862 | 13299.4980444 |
| b4629da168fc | 0 | 10 | 42631.9140713 | 42631.9140713 |

- The file does tell them apart. 4 inner shells are stored inward, all in
  995383c2e6aa (`DB25_08`, a connector). In these 153 parts no closed shell
  outside another one is stored inward.
- The other 24 are stored outward, like any body. 4902c6507a31
  (`CAAGsiStartVolumeForBoolean`) is a set of separate volumes made to try
  Boolean operations. The other three parts are versions of one servo
  (`ST3215_Servo`).
- Before the change `close_shells` turned the 4 inward shells outward, and
  `extract_closed_components` wrote all 28 as voids. Now the 4 are voids and the
  24 are solids of their own.

An exact A/B before and after the change has the same result in 340 of 340
parts: the 153 with more than one closed shell and 187 [derived: 340 - 153]
others. The exporter refuses the 5 parts with inner shells before Rule 3,
for unfitted faces or an edge spline over the limit.

The exporter can also close an open shell with planar caps, as a rescue. The
census does not use caps. With them, 4 more parts have a closed shell inside
another one, all stored outward. In a second A/B, on these 4 parts,
35bb681feef8 goes from `validation_failed` in Rule 3 to `exact_ok`, and the
other 3 keep their result.

[ADR-0012](../adr/0012-the-file-winding-says-what-is-a-cavity.md) has the
decision.

## What this does NOT show

- That the 24 outward shells are real material in the designer's model. The
  winding is the only evidence in the file. In the servo some of them are very
  thin, as a gap between two bodies would be.
- Anything about the 21 parts that do not decode.

## Reopen criterion (ADR-0008)

Reopen when a part turns up with an inner shell that is a known cavity and is
stored outward, or when a record of the store is found that names the role of a
shell.

## Sources

- `docs/evidence/data/dyn-867-cavity-parts.csv` (one row per part with several closed shells)
- `docs/evidence/data/dyn-867-cavity-shells.csv` (one row per shell of those parts)
- `docs/evidence/data/dyn-867-cavity-summary.csv`
- `docs/evidence/data/ab-c803031-26402b6-multishell-and-regression.csv` (the A/B)
- `docs/evidence/data/ab-c803031-06de361-capped-inner.csv` (the A/B of the 4 parts that need caps)
- `scripts/triage/dyn_867_cavity_census.py`
- `docs/adr/0006-preregistered-occt-exact-step-metric.md`
- `docs/evidence/2026-12-17-dyn-854-n308-top02-lump-grouping.md` (no record that groups shells)
- Issue #1166
