---
sources:
  - docs/evidence/data/dyn-892-corner-refit-census.csv
---
# dyn-892: the displacement limit does not stop the parts of N-451 any more (2026-12-22)

Issue #866 (N-451, parent #865).

## Question

N-401 refused these parts with `corner-refit-shift-exceeded`: the refit of a
corner moved it more than the 2e-3 mm of ADR-0007. How large is that move in
each part, and can the corner of the file take the place of the moved one?

## Method and reproduce

`scripts/triage/n451_corner_census.py` puts a counter around
`exact_solid._accept_corner_refit` and lets the emitter go on after a refusal,
so it sees every corner and every edge anchor. It decides each one with two
limits: the one of today, and the one that N-401 had, before #1099 and ADR-0011
added the float64 rounding term to the fit envelope. No tolerance changes.

Some parts stop today before their corners: #1181 took away two surface fits
that Rule 1 never accepted, so they end in `unfitted-faces`. Their corners were
measured with the last code before it, `ef260542`. The column `refits_code` says
which code gave each row.

```sh
python scripts/triage/n451_corner_census.py --corpus-root DIR --part 28a7585a1d91 --out rows/
python scripts/triage/n451_corner_census.py --merge rows/ --earlier rows-ef260542/
python scripts/triage/n451_corner_census.py --check
```

## Result

<!-- dyn-892:result-table:begin (written by the script from the CSV; do not edit) -->
| emitter today | parts | corner refits | refused by the N-401 limit | refused today | corner kept |
|---|---:|---:|---:|---:|---:|
| `edge-spline-exceeded` | 10 | 3670 | 19 | 0 | 126 |
| `step` | 2 | 502 | 4 | 0 | 16 |
| `unfitted-faces` | 6 | 25562 | 9 | 0 | 58 |
| all | 18 | 29734 | 32 | 0 | 200 |
<!-- dyn-892:result-table:end -->

**No corner is refused today.** The code already does what the issue asks for:
when the refit would move a corner too far, the corner stays where the file has
it, if it is inside the fit envelope of its faces.

The refusals of N-401 were a rounding, not a displacement. In the parts where
the old limit still refuses a corner, that corner was over the envelope by
5.3e-15 mm at most (`worst_excess_mm`), and the refusal gave the name of the
move that it had asked for. The rounding term of ADR-0011 removed them.

`worst_kept_shift_mm` is the displacement that the issue asks to measure: the
largest move that the emitter avoided in each part. It is 1.71 mm in
`346091a9dfba` and at most 0.036 mm in the others. `82acf24bf9ed` has none: it
was already exact in N-401, and every one of its 51 refits is inside the limit.

## Limits

* `a7aef50eedd7`, `e1e7f5f056ee` and `e7fe38a146ee` were run by `claude`, in a
  corpus that still has the files of the manifest. Their public files changed.
* `step` means that the emitter writes a STEP file. This script does not
  validate it with OCCT. `346091a9dfba` writes one, but the official run does not
  count it: Rule 3 refuses its volume.
* The parts that stop at `edge-spline-exceeded` belong to #860, and the ones
  with `unfitted-faces` to #846. This note does not recover any part.
