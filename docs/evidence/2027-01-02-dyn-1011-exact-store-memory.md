---
sources:
  - docs/evidence/data/dyn-1011-exact-store-memory.csv
  - docs/evidence/data/dyn-1011-exact-store-memory-runs.csv
---
# dyn-1011: keep fewer records in memory while the emitter reads the store (2027-01-02)

Issue #872.

## Question

Can the exact-STEP emitter use less peak memory on heavy Dev parts, with the
same STEP and metadata and without taking longer?

## Method and reproduce

Sampling the resident size and the Python stack during one emit showed readers
that keep something for every record of a part:

- `stored_profiles.framed_runs` made an object for each framed record (millions
  in a large part) to keep the few of the profile classes.
- `stored_extrusions._runs` kept a tuple for each framed record.
- `framed_sweeps.read_framed_sweeps` copied every payload into one tuple.
- `stored_topology.Topology.parts` kept an entry for every record that
  `bodies` asked whether it is a body.

Base is `main` `01e0598c`, head is `b59c1e87`. Each part ran once on each side,
one core each, base and head at the same time on a 4-core cloud machine, no
validator. `e8d9a35806f5` ran a second time because other work had started on
the machine before its head run. CPU time and peak resident size are those of
the emitter process. Identity compares the SHA-256 of the STEP text without
`FILE_NAME`, the shell count, faces, metadata and refusal.

```sh
python scripts/triage/build_dyn1011_exact_store_memory.py --check
```

## Result

<!-- dyn-1011:result-table:begin (written by the builder from the CSV; do not edit) -->
| measure | base | head |
|---|---|---|
| parts run | 8 | 8 |
| largest peak memory, MB | 3756 | 3574 |
| sum of the peaks, MB | 14403 | 11886 |
| CPU s | 2064.2 | 2048.6 |
| parts with the same STEP, metadata and refusal |  | 8 |
<!-- dyn-1011:result-table:end -->

The gain depends on the part. The largest is `17930babf0fd`, the largest Dev
part file, from 3504 to 1835 MB. Parts whose peak is in other stages move by
little or not at all. The A/B on `dyn126-ncs-100`
(`docs/evidence/data/ab-01e0598-b59c1e8-dyn126-ncs-100.csv`) is all `same` at L2
and exact.

## What this does NOT show

No full Dev run, and no memory measurement outside these parts. `50cd280f35dc`
still peaks above 3.5 GB: most of that is in `stored_solid.py`, which was not
touched because another change to it is in review. The retired spline patch
cache of #1799 was left at its size: its earlier trials (dyn-965) show that a
smaller one costs CPU time for little memory. A patch that kept nothing now
counts as one entry there, so such patches are bounded too; no measured part
has one.

## Reopen criterion (ADR-0008)

A Dev part whose STEP or metadata differs between the two sides.

## Sources

- `docs/evidence/data/dyn-1011-exact-store-memory.csv` (generated)
- `scripts/triage/build_dyn1011_exact_store_memory.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #872
