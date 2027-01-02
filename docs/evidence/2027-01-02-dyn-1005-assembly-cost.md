---
sources:
  - docs/evidence/data/dyn-1005-assembly-cost.csv
  - docs/evidence/data/dyn-1005-runs.csv
---
# dyn-1005: time and peak memory of cardis assembly on the Dev products (2027-01-02)

Issue #798.

## Question

How much CPU time and memory does `cardis assembly --json` use on the Dev products, and is any of it
disproportionate?

## Method and reproduce

`scripts/triage/dyn1005_assembly_cost.py <src>` ran every Dev product with a local file, one process per
product and resolution mode, on `main` `01e0598cf` (base) and on this change (head). The two sweeps ran at
the same time, each pinned to its own core of a shared 4-core machine, one pass each. `output_identical`
compares exit code, output digest and output length.

`scripts/triage/build_dyn1005_assembly_cost.py` writes
`docs/evidence/data/dyn-1005-assembly-cost.csv` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
python scripts/triage/build_dyn1005_assembly_cost.py
python scripts/triage/build_dyn1005_assembly_cost.py --check
```

## Result

<!-- dyn-1005:result-table:begin (written by the builder from the CSV; do not edit) -->
| resolution | products | identical | exit_1 | cpu_base_s | cpu_head_s | max_cpu_base_s | max_cpu_head_s | max_rss_base_mb | max_rss_head_mb |
|---|---|---|---|---|---|---|---|---|---|
| normalised | 363 | 363 | 2 | 52.2 | 44.6 | 7.3 | 6.0 | 119 | 119 |
| identity | 363 | 363 | 2 | 99.9 | 90.4 | 11.0 | 9.6 | 456 | 454 |
<!-- dyn-1005:result-table:end -->

The time goes into decoding the mesh of each referenced part, which is needed for its bounding box. With
`track_faces` the export also grouped the triangles by face, and the assembly graph discarded that result.
`export_mesh_summary` skips it. Output is the same on every run. Nothing else stood out: the peak memory
is that of the part export, and this change does not move it.

## What this does NOT show

- Dev products with a local file only; no held-out file was opened.
- One pass per side, so a difference of a few percent on one product is noise.
- `--max-depth` and `--no-parts` were not compared; `--no-parts` decodes no mesh.
- The Rust and WASM assembly readers were not measured or changed.

## Reopen criterion (ADR-0008)

A product where `cardis assembly` takes far more CPU or memory than exporting its referenced parts once
each would reopen this; `dyn1005_assembly_cost.py` is the experiment.

## Sources

- `docs/evidence/data/dyn-1005-assembly-cost.csv` (generated)
- `docs/evidence/data/dyn-1005-runs.csv`
- `scripts/triage/dyn1005_assembly_cost.py`
- `scripts/triage/build_dyn1005_assembly_cost.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
