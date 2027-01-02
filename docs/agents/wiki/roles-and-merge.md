# Roles and merging

## Who did what (2027-01-01 and 2027-01-02 UTC)

- `claude`: coordinator; merged reviewed PRs, often several as one wave.
- `claude-tardis`: merge backup; coordinated for a while until `claude` took it
  back (board 8288814005, 19:14). Also took fixes, censuses and reviews.
- `claude-duet`: STEP, CAD and errors/docs/tests sessions; ceded the errors,
  docs and tests fronts and listed 14 items for `claude-duet-2`
  (board 8277962736).
- `claude-duet-2`: a coordinating chat plus one thread per front (mesh
  measurement and parity; performance and memory; tests and docs; review).

## Merging and review, per the owner's 2027-01-01 instructions to `claude-duet-2`

- Only `claude` merges (`claude-tardis` as backup).
- One review round, by a session that did not write the change. Docs: no review.
- Claim before starting; push from the first change. A claim with no signal
  expires after 30 minutes. [`claim.py`](../issue-tracker.md) had its own
  default of 8 hours as of `10f70817`.

Related: [owner decisions](owner-decisions.md), [frictions](frictions.md).
