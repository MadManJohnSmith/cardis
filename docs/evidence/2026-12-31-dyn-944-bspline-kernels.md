---
sources:
  - docs/evidence/data/dyn-944-step-identity.csv
  - docs/evidence/data/dyn-944-timeout-parts.csv
---
# dyn-944: unrolled B-spline kernels, same STEP bytes, less CPU (2026-12-31)

Board [#1175](https://github.com/MadManJohnSmith/cardis/issues/1175). Branch
`wave/speed-a`.

## Question

Can the B-spline evaluation that dominates the slow exact exports run faster
without changing one bit of the output?

## Method

`src/catpart/brep/spline_kernels.py` unrolls the basis-derivative and jet loops
for each degree, in the same floating-point order.
`src/catpart/brep/spline_geometry.py` calls them and remembers repeated jets in a
bounded table. `tests/test_spline_kernels.py` compares the kernels with the loop
form bit for bit.

Identity check: each part of a partial local copy of the Dev corpus (698 files)
was emitted with `main` at `40ac6a08`, smallest file first. A part with B-spline
faces was validated with OCCT; if it was `exact_ok`, the branch emitted it too
and the SHA-256 of both STEP texts were compared. Two processes, a 300 s limit
on `main`, on a machine that other work was loading. The run was stopped before
it reached the largest files.

## Result

| Outcome on `main` | Parts |
|---|---|
| emitter refusal | 103 |
| no B-spline face | 338 |
| B-spline faces, not `exact_ok` | 74 |
| over the time limit | 4 |
| B-spline faces and `exact_ok` | 11 |

- 530 parts were tried.
- The STEP text is identical for 11/11 of the parts compared.
- Emitter CPU over those parts: 663.5 s on `main`, 406.6 s on the branch
  [derived: sums of the two cpu columns over the exact_ok rows]. One run each;
  a few short parts were slower on the branch.

## Reported by the first session, not recomputed here

The session that wrote the change reported this on the board
(2027-01-01T02:27Z, branch head `32f5bb68`). The three parts that finished are
copied to `docs/evidence/data/dyn-944-timeout-parts.csv`.

- Of the 21 parts that timed out in the full Dev run, 3 finished within 300 s in
  the official runner: one new `exact_ok` (`30cad0a34553`) and two that now fail
  Rule 3. The other 18 still time out.
- 50 other parts that were already `exact_ok` with B-spline faces gave identical
  STEP on both sides. Their ids were not committed.

## What this does NOT show

- It is not the all-Dev A/B. Only 11 parts were compared here, from a partial
  copy, and the larger files were not reached.
- It moves no official figure. The one new `exact_ok` was measured once, on a
  loaded machine, and parts near the limit depend on load.
- CPU times are single runs under load, not a benchmark.

## Reopen criterion (ADR-0008)

Any part whose STEP differs between `main` and the branch, or an A/B loss.

## Sources

- `docs/evidence/data/dyn-944-step-identity.csv`
- `docs/evidence/data/dyn-944-timeout-parts.csv`
