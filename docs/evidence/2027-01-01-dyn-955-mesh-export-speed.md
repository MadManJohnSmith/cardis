---
sources:
  - docs/evidence/data/dyn-955-mesh-export-speed.csv
  - docs/evidence/data/dyn-955-runs.csv
  - docs/evidence/data/dyn-955-all-dev.csv
---
# dyn-955: Mesh export speed (2027-01-01)

Issue #798.

## Question

On the Dev parts where `catpart-inspect` plus `catpart-export` take longest,
can the time come down with every output byte unchanged?

## Method and reproduce

`scripts/triage/dyn955_mesh_export_sweep.py` times each file in a forked child
of a warm parent, pinned to one core of a 4-core cloud container (Python 3.13),
and digests exit code, stdout, stderr and PLY. Arms: `base` = `d52fdc4e`;
`new` = base plus this change; `am` = base plus `wave/claude-am` (PR #1725);
`both` = `am` plus this change. The slowest parts were picked from one `base`
run over the Dev files on disk (`dyn-955-all-dev.csv`), then timed three times
per arm, arms interleaved (`dyn-955-runs.csv`).

A profile of `base` on those parts showed `mesh_stats` as the largest cost.
PR #1725 already speeds `mesh_stats`, so this change leaves it alone. It adds
`is_manifold` for the calls that read only `.manifold`, and streams the PLY
body through precompiled packers. Rust is unchanged: no behaviour changes.

`scripts/triage/build_dyn955_mesh_export_speed.py` writes
`docs/evidence/data/dyn-955-mesh-export-speed.csv` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
taskset -c 1 python scripts/triage/dyn955_mesh_export_sweep.py <checkout> /tmp/out.csv [sha12-list]
python scripts/triage/build_dyn955_mesh_export_speed.py --check
```

## Result

<!-- dyn-955:result-table:begin (written by the builder from the CSV; do not edit) -->
| key | value |
|---|---|
| slowest parts timed | 20 |
| slowest parts, export s, base, mean of runs | 79.9 |
| slowest parts, export s, base, min-max | 76.8-81.6 |
| slowest parts, export s, new, mean of runs | 63.9 |
| slowest parts, export s, new, min-max | 62.0-66.1 |
| slowest parts, export s, am, mean of runs | 54.7 |
| slowest parts, export s, am, min-max | 51.9-58.9 |
| slowest parts, export s, both, mean of runs | 50.7 |
| slowest parts, export s, both, min-max | 49.8-51.3 |
| Dev files run | 1682 |
| all files, inspect s, base, one run | 18.3 |
| all files, inspect s, new, one run | 18.8 |
| all files, inspect s, both, one run | 19.5 |
| inspect outputs that differ from base (new or both) | 0 |
| all files, export s, base, one run | 153.9 |
| all files, export s, new, one run | 128.8 |
| all files, export s, both, one run | 105.9 |
| export outputs that differ from base (new or both) | 0 |
<!-- dyn-955:result-table:end -->

The change lowers export time on its own, and lowers it a little further on top
of PR #1725, which gives most of the available gain. No output digest differs.
`inspect` was not changed: its time is small next to export.

## What this does NOT show

Timings come from one shared container with other jobs on other cores; read
differences of a few percent as noise. The all-files totals are a single run
per arm. Dev files that did not download, held-out parts, other Python versions
and the Rust/WASM path were not timed. Memory is out of scope. The remaining
hot spots (`EdgeGuard.admit`, loop triangulation in `composite.py`) were not
changed because open PRs edit that file.

## Reopen criterion (ADR-0008)

A profile after PR #1725 and the composite PRs merge that again shows one
function above a tenth of export time on these parts: optimise it and rerun the
sweep with the digests compared.

## Sources

- `docs/evidence/data/dyn-955-mesh-export-speed.csv` (generated)
- `scripts/triage/build_dyn955_mesh_export_speed.py`
- `scripts/triage/dyn955_mesh_export_sweep.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
