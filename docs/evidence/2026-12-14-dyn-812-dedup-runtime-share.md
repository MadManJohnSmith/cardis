# dyn-812: runtime share of the stage-15 unordered dedup (2026-12-14)

Issue #906 (N-620), parent #80. Measurement only: no change to `src/` or
`port/src/` is committed.

## Question

The laws registry (`docs/evidence/data/phase4-laws-registry.csv`) says the
stage-15 unordered-triangle dedup (`_apply_unordered_dedup` in
`src/catpart/geometry/composite.py`, called once from
`decode_composite_store`; `apply_unordered_dedup` in
`port/src/geometry/composite.rs`) is invoked on 1,064 parts and changes none
(0 drops, 0 declines). What does that call cost in the fitness sweep,
`python -m catpart.fitness.speed sweep`, per part and in total? Keep it or
retire it?

## Sample

Dev only: the manifest rows with `split == dev` and `kind == part`
(1,381 parts, all present in the local corpus). No held-out file was opened.

The sample is the first 100 of those parts, in ascending sha256 order, on
which the dedup is invoked at `main @ 4422477`. `select` exports each part
in-process with a counter around the call and stops at the 100th part that
calls it: it probed 138 parts, skipped 38 that do not reach the call (not
composite stores) and took 100. Every one of the 138 exported `ok`; on the
100, the call ran once per part and dropped and declined nothing
([`dyn-812-dedup-sample.csv`](data/dyn-812-dedup-sample.csv)).

## Method

Five arms, each one `speed sweep` process over the 100 parts (a directory of
symlinks named by sha12, so the sweep order is the sha256 order):

* `py-with`, `py-without`: engine `python` (the in-process reference seams).
  The "without" toggle is a monkeypatch in the sweep's child process that
  replaces `_apply_unordered_dedup` with a function returning the triangles
  unchanged. `src/` is not edited.
* `py-timed`: engine `python` with `perf_counter` around each call, giving
  the time spent inside the call per part (the direct cost, independent of
  the noise of a difference between two sweeps).
* `rust-with`, `rust-without`: engine `fast` (Python L1 + the port's
  `fidelity-cli` L2, the recommended sweep engine). `rust-with` is a normal
  `cargo build --release --locked` of `main @ 4422477`; `rust-without` is the
  same build with the one call removed
  ([`dyn-812-no-dedup-rust.patch`](data/dyn-812-no-dedup-rust.patch)),
  applied locally, built, copied out and reverted (the rebuild after the
  revert is byte-identical to `rust-with`). Each Rust sweep uses a fresh
  cache file, so every part is a cache miss.

5 rounds. Round `r` runs the five arms in an order rotated by `r`, so every
arm runs once in every slot (a Latin square), which spreads any drift in
machine load evenly over the arms. The corpus files are read once before
round 1 to warm the page cache.

Machine: 4 CPUs (`os.cpu_count()`), Intel Xeon @ 2.10 GHz, Linux x86_64,
Python 3.13.18, rustc 1.99.1. Timings are specific to this machine. Other
agents ran on the same machine during round 1 and the first two arms of
round 2 (1-minute load average 1.1-8.5 around those sweeps, recorded per
sweep in the runs CSV); from round 2's third arm on it was 0.9-1.1, i.e.
this run alone. That noise is controlled by the rotation above, by
taking medians over rounds, by pairing each round's with/without sweeps,
and by the direct `py-timed` measurement. Nothing was niced or pinned.

The part `13bb5c0c4961` (the decoder-bound dyn-40 part, ~270k triangles)
takes ~181 s of Python L2 and ~102 s of Rust L2, 89-95% of each sweep. Its
run-to-run noise (several seconds) is larger than the whole dedup cost of the
sample, so the tables also give every total without it.

## Result

<!-- dyn-812:result-table:begin (written by the harness from the CSVs; do not edit) -->
Per sweep (from the runs CSV; median over rounds, min-max in brackets):

| arm | engine | rounds | total wall s | wall ms/part | L2 ms/part |
|---|---|---:|---|---|---|
| `py-with` | `python` | 5 | 204.60 (194.65-211.50) | 2046.00 (1946.45-2115.04) | 2037.44 (1937.88-2104.20) |
| `py-without` | `python` | 5 | 202.81 (195.84-205.12) | 2028.08 (1958.37-2051.17) | 2019.36 (1949.59-2042.07) |
| `py-timed` | `python` | 5 | 197.95 (196.91-202.03) | 1979.46 (1969.07-2020.34) | 1971.21 (1960.85-2011.87) |
| `rust-with` | `fast` | 5 | 108.01 (106.20-111.45) | 1080.14 (1061.99-1114.55) | 1071.47 (1053.37-1105.44) |
| `rust-without` | `fast` | 5 | 110.41 (108.03-116.05) | 1104.09 (1080.32-1160.50) | 1094.92 (1071.78-1151.46) |

Per part (from the parts CSV; each part's L2 is its median over rounds; `13bb5c0c4961` is the heaviest part):

| arm | sum of part L2 s | sum without `13bb5c0c4961` s | median part L2 ms |
|---|---:|---:|---:|
| `py-with` | 203.71 | 22.72 | 28.10 |
| `py-without` | 201.84 | 20.12 | 24.27 |
| `py-timed` | 197.36 | 21.96 | 27.76 |
| `rust-with` | 107.27 | 4.85 | 8.41 |
| `rust-without` | 109.36 | 4.51 | 8.02 |

With minus without:

| engine | median wall ms/part | sum of part L2, ms/part | same without the heaviest part, ms/part | per round, paired, without the heaviest part: median (min-max) ms/part |
|---|---:|---:|---:|---|
| python | +17.92 (+0.9%) | +18.69 (+0.9%) | +26.19 (+11.4%) | +21.72 (+5.96 to +31.62) |
| fast (Rust L2) | -23.95 (-2.2%) | -20.82 (-1.9%) | +3.45 (+7.1%) | +3.23 (+2.22 to +4.52) |

Direct cost inside the call (`py-timed`, `perf_counter` around each call):

| measure | value |
|---|---:|
| dedup ms/part over the 100 parts, median over rounds (min-max) | 30.933 (29.807-32.311) |
| dedup share of L2, sum over parts | 1.57% |
| same without `13bb5c0c4961` | 10.67% |
| dedup ms/part without `13bb5c0c4961`, per round: median (min-max) | 23.502 (22.884-24.813) |
| per-part dedup ms: median / max (`086a4effaab7`) | 3.495 / 926.678 |
| per-part share of that part's L2: median / p90 / max (`0018baa84f3b`) | 11.66% / 14.00% / 15.73% |
| calls per part (min-max) | 1-1 |

Outputs: the classification and L2 fields of every sweep hash to 1 distinct digest(s) over 25 sweeps (`9518955cb28f3e33`).
<!-- dyn-812:result-table:end -->

The outputs never change: with and without the call, in both engines, the
classification and L2 fields of all 25 sweeps are identical (one digest).
That agrees with the registry's 0 drops / 0 declines.

## Reading

* The cost is real and steady. On a manifold mesh (every part here) the call
  does one thing: a full `mesh_stats` pass over the assembled triangles to
  find the mesh manifold, and returns. Measured inside the call it is
  3.5 ms on the median part and 23.5 ms/part on average without the heaviest
  part (22.9-24.8 over the 5 rounds), i.e. 10.7% of the Python L2 export
  time of those 99 parts; the median part spends 11.7% of its L2 in it. With
  `13bb5c0c4961` included the share is 1.6% of the sweep, because that one
  part's 180 s dominate and the dedup takes only ~0.8 s of it.
* The Python wall-clock difference agrees with the direct measurement
  (+21.7 ms/part paired median, +26.2 ms/part from per-part medians, both
  without the heaviest part) but is noisier (+6.0 to +31.6 over the rounds).
  On whole sweeps the difference (+17.9 ms/part, +0.9%) is inside the
  heaviest part's noise.
* Rust (`fast`, the engine the sweep recommends): +3.2 ms/part paired median
  without the heaviest part, positive in every round (+2.2 to +4.5), about 7%
  of Rust L2 on those 99 parts. On whole sweeps the sign flips (-24 ms/part)
  because of the heaviest part's noise; that number is noise, not a saving.

## Recommendation

**Retire**, on the runtime evidence: the call changes no output on this
sample (and on all 1,064 parts per the registry) and costs about a tenth of
the Python L2 export and about 7% of the Rust L2 export on a typical composite
part. This note settles only the runtime half of #80's step 1. Before the
retirement lands, #80 still asks to check whether a synthetic fixture,
historical evidence or a benchmark (Audi, Ducati, the submarine) depends on
the dedup, and the retirement itself must keep baseline A byte-for-byte and
re-run full parity (Python and Rust together). If one of those checks finds a
store family it protects, the cheaper alternative is to keep the dedup and
reuse a manifold result the pipeline already has instead of recomputing
`mesh_stats`; that is not measured here.

## Reproduce

```bash
# 1. the sample (needs the Dev corpus; Dev rows only)
PYTHONPATH=src python -B scripts/triage/dyn812_dedup_runtime_share.py select --corpus-root CORPUS
# 2. the two Rust binaries
(cd port && cargo build --release --locked && cp target/release/fidelity-cli /tmp/fidelity-cli-with)
git apply docs/evidence/data/dyn-812-no-dedup-rust.patch
(cd port && cargo build --release --locked && cp target/release/fidelity-cli /tmp/fidelity-cli-without)
git checkout port/src/geometry/composite.rs
# 3. the 25 sweeps (~70 min here), then the summary and this table
PYTHONPATH=src python -B scripts/triage/dyn812_dedup_runtime_share.py run --corpus-root CORPUS \
    --rust-with /tmp/fidelity-cli-with --rust-without /tmp/fidelity-cli-without --rounds 5
# the gate: corpus-free, rebuilds the summary CSV and the table above from the raw CSVs
python scripts/triage/dyn812_dedup_runtime_share.py --check
```

A re-run gives other seconds: sweep timings are not reproducible byte for
byte. So `--check` (registered in `scripts/triage/checks.toml`) does not
re-time anything. It checks that the sample is the sha256-ordered Dev prefix
of the manifest with 100 parts, that every sweep covered exactly those
parts, and that the summary CSV and the result table are what the committed
raw CSVs give.

## Files

* [`dyn-812-dedup-sample.csv`](data/dyn-812-dedup-sample.csv): the 138
  probed parts, `in_sample` marks the 100.
* [`dyn-812-dedup-runs.csv`](data/dyn-812-dedup-runs.csv): one row per sweep
  (round, slot, arm, wall/L1/L2 seconds, direct dedup seconds, outputs
  digest, load average before and after, CPU count, commit).
* [`dyn-812-dedup-parts.csv`](data/dyn-812-dedup-parts.csv): one row per
  sweep and part (L1/L2 ms; dedup ms and calls in `py-timed`).
* [`dyn-812-dedup-summary.csv`](data/dyn-812-dedup-summary.csv): the per-arm
  summary, derived.
* [`dyn-812-no-dedup-rust.patch`](data/dyn-812-no-dedup-rust.patch): the local
  Rust toggle (measurement only, never committed to `port/src/`).
* [`scripts/triage/dyn812_dedup_runtime_share.py`](../../scripts/triage/dyn812_dedup_runtime_share.py):
  the harness.
