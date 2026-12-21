# Coding standards

Read during review. Each rule here needs judgement; whatever a script can decide
is a check in `scripts/hooks/pre-commit`, `scripts/check.sh` or CI instead.

## Tests use the real producer

When code consumes another tool's output, its test gets that output by running
the tool (or its `replay`/`build` function), so the fixture is a state the
producer can return. A hand-written fixture is fine only for a format the repo
does not produce.

*Why:* the first `sweep_claims.py` tests fed it a live claim that had already
expired. `claim.py` never returns that state, so the tests were green while the
sweeper could not find a single claim (#939).

## A negative needs a positive control

A scan, census or decoder that reports "none found" has a test that plants one
positive in the same input format and finds it, at the edges too: across a chunk
boundary, at the maximum length. The note states every cap the scan applies.

*Why:* the first scan of #1119 cut each run of values at 64 and never tried a
list that crossed the cut. Its "0 candidates" did not cover what it claimed.
