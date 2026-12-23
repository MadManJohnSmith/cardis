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
measured with the last code before it, `ef260542`. The column `refits_code` has
the last commit that changed `src/catpart` in the code of each row: `26402b64` is
the one of `ef260542`, and `0420bcc2` the one of today. The N-401 limit is the
limit of today without its rounding term; the code of N-401 itself did not run.

```sh
python scripts/triage/n451_corner_census.py --corpus-root DIR --part 28a7585a1d91 --out rows/
python scripts/triage/n451_corner_census.py --merge rows/ --earlier rows-ef260542/
python scripts/triage/n451_corner_census.py --check
```

## Result

<!-- dyn-892:result-table:begin (written by the script from the CSV; do not edit) -->
| emitter today | parts | corner refits | refused by the N-401 limit | refused by the limit of today | corner kept |
|---|---:|---:|---:|---:|---:|
| `edge-spline-exceeded` | 10 | 3670 | 19 | 0 | 126 |
| `step` | 2 | 502 | 4 | 0 | 16 |
| `unfitted-faces` | 6 | 25562 | 9 | 0 | 58 |
| all | 18 | 29734 | 32 | 0 | 200 |

| code that read the corners (`refits_code`) | parts | corner refits | refused by the N-401 limit | refused by the limit of today | corner kept |
|---|---:|---:|---:|---:|---:|
| `0420bcc2` | 12 | 4172 | 23 | 0 | 142 |
| `26402b64` | 6 | 25562 | 9 | 0 | 58 |

* Largest `worst_excess_mm`: 5.3e-15 mm.
* `worst_kept_shift_mm`: 1.71 mm in `346091a9dfba`, and from 0.00759 to 0.036 mm in the other 16 parts that have one.
* `82acf24bf9ed`: 51 refits, all of them taken. N-401 has it as `exact_ok`.
<!-- dyn-892:result-table:end -->

**The limit of today refuses no corner.** The current code shows it in the 12
parts that reach their corners. The other 6 stop before them since #1181, so
their corners were read with the code just before it, which has the same limit.

The code already does what the issue asks for. When a refit does not pass, by
its shift, by its residual or because the solver failed, the corner stays where
the file has it, if it is inside the fit envelope of its faces.

The refusals of N-401 were a rounding, not a displacement. In the parts where
the old limit still refuses a corner, that corner was over the envelope by the
tiny `worst_excess_mm` above, and the refusal gave the name of the move that it
had asked for. The rounding term of ADR-0011 removed them.

`worst_kept_shift_mm` is the displacement that the issue asks to measure: the
largest move of a refit that the emitter did not take. `kept_seed` counts all
the refits that were not taken, for any of the three reasons. The largest of
each part is over the 2e-3 mm limit in every part that has one.

## Limits

* `a7aef50eedd7`, `e1e7f5f056ee` and `e7fe38a146ee` were run by `claude`, in a
  corpus that still has the files of the manifest. Their public files changed.
* `step` means that the emitter writes a STEP file. This script does not
  validate it with OCCT. `346091a9dfba` writes one, but the official run does not
  count it: Rule 3 refuses its volume.
* The parts that stop at `edge-spline-exceeded` belong to #860, and the ones
  with `unfitted-faces` to #846. This note does not recover any part.
