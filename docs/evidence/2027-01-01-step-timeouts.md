---
sources:
  - docs/evidence/data/step-timeouts-26.csv
  - docs/evidence/data/step-timeouts-same-verdict.csv
---

# step-timeouts: Dev parts whose exact-STEP validation hit the 60 s limit

## Question

Which Dev parts that ended in `worker_timeout` pass Rules 1-3 when the validator has time, and can it finish those within 60 s with no change of rule or tolerance?

## Method

- Each listed part was exported and validated with the official runner at the default 60 s limit, one process, on a 4-core machine shared with other work. `validate_s_before` is the validator of `main` at `29eb7ff7` on the same exports: a limit of 150 s, the response only (part `17930babf0fd`: the runner at `47a9c21f`).
- The change: a mesh vertex needs no exact distance when a corner, a point of a trim edge, or a perpendicular foot inside the trim is already within the running maximum. Before, only the foot on a B-spline face was used, after a search over the whole surface.
- Control: a random sample of Dev parts outside the list (seed 20270101, exports under 20 s), old and new validator on the same STEP, every response field compared.

## Result

- 26 parts: 14 pass and 12 fail. All 14 are `exact_ok` at the default limit.
- The 12 fail on the vertex distance of Rule 3 and on nothing else: 0.00106 to 0.0111 mm against 0.001 mm. 10 of them now get that verdict within the limit; 2 (`bdc6c8855f29`, `dc69d8cb907b`) still time out. Their time is the STEP transfer and single kernel distance queries of seconds each. Nothing was done for them.
- Control: 241 parts, the same side of the limit and the same other fields in 241; no distance differs by more than 1e-10 mm.

## What this does NOT show

- This is not the official exact-STEP figure, and not an A/B over all Dev parts.
- `17930babf0fd` (67,116 faces) is at the edge: 60 s in the worker when measured alone, of which about 50 s are the kernel's STEP read, transfer and shape check. A slower or busier machine can time out again.
- Three of the 14 (`0eff8ecfb84e`, `2039ff97e18d`, `b4629da168fc`) already finished within 60 s on `main` here. They were in the list from an earlier run.
- The distance can be smaller than the kernel's own. On `ccbb7862d8b2` the kernel query stops at a foot 0.000251 mm away on a B-spline face where another foot is 0.0000075 mm away. A vertex the kernel puts over 0.001 mm for that reason would now pass. None was seen.
- The distances of the 2 parts that time out come from a run with no limit of an earlier state of this change.

## Reopen criterion (ADR-0008)

Reopen for the 12 if their export changes: the distance is between the exported faces and the mesh, and the kernel measures the same.

## Sources

- `docs/evidence/data/step-timeouts-26.csv`
- `docs/evidence/data/step-timeouts-same-verdict.csv`
