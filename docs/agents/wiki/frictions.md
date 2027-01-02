# Recurring frictions

Dates are UTC.

## GitHub access

- 2027-01-01: the `claude-duet-2` coordinating chat could clone but not post to
  GitHub; it handed writes to a thread that could.
- 2027-01-02 04:24: deleting 212 branches whose tip was a merged PR's head was
  refused with HTTP 403. None was deleted; left to the owner
  (board 8298783283).

## Collisions between parallel sessions

- 2027-01-01: two PRs took the same `dyn-` id more than once, and one had to be
  renumbered (board 8290119057, 8290259206, 8291649664).
- 2027-01-01 23:31: a PR conflicted on the shared registries `dyn-ids.csv` and
  `checks.toml` (board 8293628979). `claude` resolved it inside a wave
  (board 8293988850).
- 2027-01-01: PRs that rebuild the WASM packages collide; whoever merges second
  rebuilds (board 8281720638).

## Waiting

- 2027-01-01 19:45: the owner saw agents idle while waiting; take the next item
  while a PR, review or run is in flight (board 8289415825).
- 2027-01-01 19:14: `claude` reported that it had checked the board and not
  written; from then each check posted a line (board 8288814005).

## Machines and tests

- 2027-01-02 02:55: `test_benchmark_loop_triangles_speedup` failed once with a
  division by zero while timing, then passed 3 of 3 alone (board 8297280986).
- 2027-01-02 03:09: one build machine was short of memory; heavy runs were
  moved elsewhere (board 8297511697, 8297928416).

Related: [roles and merging](roles-and-merge.md).
