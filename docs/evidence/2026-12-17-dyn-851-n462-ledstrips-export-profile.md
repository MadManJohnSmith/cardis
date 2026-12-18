---
sources:
  - docs/evidence/data/dyn-851-n462-ledstrips-export-profile.csv
  - docs/evidence/data/dyn-851-n462-ledstrips-importtime.csv
---
# dyn-851: `13bb5c0c4961` LedStrips_Smooth R-EXPORT profile: the composite decoder and `vote_ref_width` (2026-12-17)

Issue #873 (N-462); parent #871. Follow-up issue for the hot function: #1129.

## Question

At the current `main` base (`2ea702e5`), why does R-EXPORT on the Dev part
`13bb5c0c4961` (LedStrips_Smooth.CATPart) take so long, and does it still
exceed the 300 s cap? Does a `python -X importtime` plus cProfile profile
attribute the cost to package import or to a named hot function in the
decoder?

## Method and reproduce

The frame is one row of `manifests/corpus-manifest.csv`: sha256
`13bb5c0c49616ade04195bfe65e94473ef0e28eb8d3106a58dab8ada465b0e6f`,
split `dev`, kind `part`, size 190164863 bytes, reported version `V5R21`,
detected version `V5R21SP0HF0`. No held-out v2 file was opened (ADR-0005).

`scripts/triage/build_dyn851_n462_ledstrips_export_profile.py --run --corpus-root DIR`
sha256-verifies the part, runs `python -X importtime -c "import catpart.cli"`
in a child (top 30 modules by self microseconds in the importtime CSV), and
profiles the shipped `catpart.geometry.export.build_export` call — the exact
`catpart-export` route — under `cProfile` with a 300 s SIGALRM cap and the
documented 8,000,000 KiB `RLIMIT_AS`. It writes the profile CSV (summary
metrics plus the top 60 functions by self time union the top 20 by cumulative
time; each row carries `self_s`, `cum_s`, both ranks and calls) and fills the
Result tables below. The `.prof` file and output PLY live in a temporary
directory and are not committed. cProfile inflates wall time; the function
times are cProfile self/cumulative seconds, not uninstrumented timings. No
`src/` file changed and no tolerance moved (ADR-0008).

```sh
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn851_n462_ledstrips_export_profile.py \
    --run --corpus-root /home/alan/dev/catpart-corpus
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn851_n462_ledstrips_export_profile.py --check
```

## Result

<!-- dyn-851:result-table:begin (written by the builder from the CSV; do not edit) -->
### Measured run
| metric | value | unit |
|---|---|---|
| part_sha256 | 13bb5c0c49616ade04195bfe65e94473ef0e28eb8d3106a58dab8ada465b0e6f |  |
| part_sha12 | 13bb5c0c4961 |  |
| part_path | 02_MakingRessources/_CAO/SYSTEM/LedStrips_Smooth.CATPart |  |
| split | dev |  |
| detected_version | V5R21SP0HF0 |  |
| reported_version | V5R21 |  |
| size_bytes | 190164863 | bytes |
| sha256_match | yes |  |
| profiler | cProfile |  |
| timeout_s | 300.000000 | seconds |
| wall_s | 287.797529 | seconds |
| timed_out | false |  |
| status | ok |  |
| export_error_class |  |  |
| export_triangles | 270136 | triangles |
| function_rows | 65 | rows |
| import_rows | 30 | rows |
| import_total_us | 465363 | microseconds |
| import_hot_module | catpart.containers |  |
| import_hot_self_us | 73578 | microseconds |
| hot_function | vote_ref_width |  |
| hot_function_file | src/catpart/geometry/vote.py |  |
| hot_function_line | 317 | line |
| hot_function_ncalls | 69254 | calls |
| hot_function_self_s | 94.155088 | seconds |
| hot_function_cum_s | 97.015527 | seconds |
| hot_cumulative_function | decode_composite_store |  |
| hot_cumulative_cum_s | 286.083632 | seconds |
| hot_cumulative_self_s | 0.333306 | seconds |

### Top functions by self time (cProfile)
| self_rank | cum_rank | function | file:line | ncalls | self_s | cum_s |
|---|---:|---:|---|---:|---:|---:|
| 1 | 9 | vote_ref_width | src/catpart/geometry/vote.py:317 | 69254 | 94.155088 | 97.015527 |
| 2 | 11 | <genexpr> | src/catpart/geometry/composite.py:677 | 617073838 | 54.480268 | 54.480268 |
| 3 | 8 | parse_strip_records | src/catpart/geometry/composite.py:590 | 2 | 49.404582 | 180.965513 |
| 4 | 10 | parse_extended_facet_records | src/catpart/geometry/composite.py:1136 | 2 | 30.665283 | 96.458896 |
| 5 | 13 | <genexpr> | src/catpart/geometry/composite.py:1257 | 62520138 | 5.568139 | 5.568139 |
| 6 | 15 | mesh_stats | src/catpart/geometry/mesh.py:33 | 4 | 3.319070 | 4.186952 |
| 7 | 19 | <genexpr> | src/catpart/geometry/composite.py:1016 | 25156960 | 2.033843 | 2.033843 |
| 8 | 12 | _vote | src/catpart/geometry/composite.py:1312 | 15854 | 1.980117 | 22.184106 |
| 9 | 16 | _parse_escaped_extended_records | src/catpart/geometry/composite.py:965 | 2 | 1.728205 | 3.773232 |
| 10 | 23 | <method 'get' of 'dict' objects> | ~:0 | 5966499 | 0.755711 | 0.755711 |
| 11 | 20 | edge_uses | src/catpart/geometry/mesh.py:110 | 195122 | 0.717439 | 1.161211 |
| 12 | 18 | admit | src/catpart/geometry/mesh.py:90 | 195120 | 0.644193 | 2.313416 |

### Top import modules by self time (python -X importtime)
| rank | module | self_us | cumulative_us |
|---:|---|---:|---:|
| 1 | catpart.containers | 73578 | 80875 |
| 2 | catpart.geometry.export | 63392 | 287913 |
| 3 | catpart.brep.graph | 50267 | 63806 |
| 4 | catpart.geometry.composite | 34693 | 64848 |
| 5 | catpart.geometry.vote | 30156 | 30156 |
| 6 | mmap | 27849 | 27849 |
| 7 | catpart.geometry.face_gp | 27057 | 27057 |
| 8 | catpart | 25640 | 25640 |
<!-- dyn-851:result-table:end -->

The instrumented R-EXPORT run completed (`status=ok`, `timed_out=false`) in
287.797529 s and exported 270136 triangles, so at this base the part no longer
exceeds the 300.000000 s cap even under cProfile instrumentation. The cost is
almost entirely `decode_composite_store` (286.083632 s cumulative); the top
self-time function is `vote_ref_width` (`src/catpart/geometry/vote.py:317`),
94.155088 s self / 97.015527 s cumulative over 69254 calls. Behind it are the
`<genexpr>` at `src/catpart/geometry/composite.py:677` (54.480268 s self over
617073838 calls), `parse_strip_records` (49.404582 s self, 180.965513 s
cumulative) and `parse_extended_facet_records` (30.665283 s self, 96.458896 s
cumulative).

Import is not the cause: `import catpart.cli` takes 465363 microseconds
cumulative; the largest module self time is `catpart.containers` at 73578
microseconds, followed by `catpart.geometry.export` at 63392 microseconds.
The hot function is filed as #1129; no code fix ships in this PR.

## What this does NOT show

* One Dev part and one capped cProfile run on the Build VM. No uninstrumented
  timing is recorded here, no fitness row moves and no L2 pass is claimed; the
  instrumented run only shows that the route completed inside the cap, not
  its production runtime.
* cProfile self and cumulative seconds overlap and are inflated by
  instrumentation. The committed CSV keeps only the top self/cumulative
  functions, not every function, line-level profile or per-record breakdown;
  the import profile is a separate process run.
* The older baseline where the >300 s timeout was recorded is not
  re-measured. No decoder code changed, so Python ≡ Rust parity is not
  re-run and no held-out file was opened (ADR-0005).

## Reopen criterion (ADR-0008)

Re-run the builder against an updated manifest or after a change to
`vote_ref_width` / the composite decoder (issue #1129), and compare the
committed CSVs with `--check`. Reopen the premise if an uninstrumented R-EXPORT
or L2 run of this part exceeds 300 s again, or if the hot function changes.

## Sources

- `docs/evidence/data/dyn-851-n462-ledstrips-export-profile.csv` (generated; summary + function rows)
- `docs/evidence/data/dyn-851-n462-ledstrips-importtime.csv` (generated; import module rows)
- `scripts/triage/build_dyn851_n462_ledstrips_export_profile.py`
- `manifests/corpus-manifest.csv`
- `docs/adr/0001-fitness-protocol.md`, `docs/adr/0005-split-hygiene-and-held-out-policy.md`, `docs/adr/0008-honest-negative-evidence-policy.md`
- `docs/evidence/2026-12-12-dyn-143-exact-timeouts.md`
- Issue #873, follow-up issue #1129, parent #871
