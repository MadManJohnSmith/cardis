# Evidence: fuzzing the parsers (dyn-834, N-803, #926)

**Date**: 2026-12-15
**Status**: targets committed; a short stdlib-mutation run is done and found
one crash family (F1, below). The 1 h coverage-guided run (cargo-fuzz on
`port/`, atheris on Python) has **not** run: neither tool is installed on the
machine that ran this.
**Issue**: #926 (`N-803`, parent #923, map #798).
**Method**: `port/fuzz/` (cargo-fuzz targets), `port/examples/fuzz_mutate.rs`
(stdlib Rust runner), `scripts/fuzz_parsers.py` (Python: stdlib runner and
atheris entry point); test `tests/test_fuzz_parsers.py`. `src/` and
`port/src/` are untouched.

Data committed with this note:

- [`dyn-834-parser-fuzz-runs.csv`](data/dyn-834-parser-fuzz-runs.csv): one
  row per engine x language x target, with the run length, the executions,
  the unique crash sites, and the rows that did not run;
- `tests/fixtures/fuzz/`: the two minimized crash reproducers of F1.

## 1. Question and answer

L1 says "clean parse": a parser handed any bytes returns or raises its
documented refusal. Does that hold for the header, container table, trailer
and store-span parsers on mutated input, Python and Rust alike?

**No, for the store-span parser.** `block_name` (Python
`src/catpart/geometry/store.py`, Rust `port/src/geometry/store.rs`) reads one
or two bytes past the end of the buffer when a storage block's
`CATUnicodeString` name header is cut at the end of the file. The header,
container table and trailer parsers raised nothing in the run.

## 2. Method and reproduce

### Targets

The same four targets in both languages (Rust bodies:
`port/fuzz/targets.rs`; Python: `scripts/fuzz_parsers.py`):

| Target | Calls | Documented refusals (not findings) |
| --- | --- | --- |
| `header` | `parse_header` | `HeaderError` / `NotACatiaContainerError` |
| `container_table` | `parse_container_table` + `detect_kind` | empty list |
| `trailer` | `parse_trailer` (+ `parse_registration`) | `None` |
| `store_span` | `valid_blocks`, then `locate_store` on every block, with the outer dword8 as `geometry/export` passes it | `ExportError`, `None` |

A Rust panic or any other Python exception is a finding.

### Seeds

Only the synthetic fixtures of `tests/fixtures_gen.py`: `build_fixture` for
every valid and corrupted variant, both kinds, plus the see-body crease
fixture (185 seeds, about 1.1 MB). No corpus file was read, Dev or held-out
(ADR-0005). The seeds are generated, not committed:

```sh
python scripts/fuzz_parsers.py --write-seeds port/fuzz/corpus   # one dir per target
```

### Engines and how to run them

1. **cargo-fuzz (libFuzzer, coverage-guided), Rust.** Needs `cargo install
   cargo-fuzz` and a nightly toolchain (the pinned 1.99.1 toolchain cannot
   build it); `port/fuzz/` is its own package with an empty workspace, so the
   port's `cargo build/test/clippy` and its dependency set are unchanged.
   From `port/`:

   ```sh
   python ../scripts/fuzz_parsers.py --write-seeds fuzz/corpus
   cargo +nightly fuzz run store_span fuzz/corpus/store_span -- -max_total_time=3600
   ```

   Same for `header`, `container_table`, `trailer`. A crash lands in
   `port/fuzz/artifacts/<target>/`; minimize it with `cargo +nightly fuzz
   tmin <target> <file>` and commit it under `tests/fixtures/fuzz/`.
2. **atheris (coverage-guided), Python.** Needs `pip install atheris`:

   ```sh
   python scripts/fuzz_parsers.py --engine atheris --target store_span \
       /tmp/seeds/store_span -- -max_total_time=3600
   ```

   (seeds from `--write-seeds /tmp/seeds`; arguments after the seed
   directory go to libFuzzer).
3. **Stdlib mutation runners (what ran here).** Blind mutation (bit flips,
   interesting dwords, parser tokens such as `V5_CFV2`, `CB0001`, `CB__END`,
   `CATStorageProperty`, the B1 anchor; deletes, inserts, truncation, splices
   between seeds), deterministic per RNG seed, no coverage feedback:

   ```sh
   python scripts/fuzz_parsers.py --write-seeds /tmp/seeds
   cd port && cargo run --release --example fuzz_mutate -- store_span /tmp/seeds/store_span 600 803 /tmp/crashes
   python scripts/fuzz_parsers.py --target store_span --seconds 600 --rng-seed 803 --crash-dir /tmp/crashes
   ```

   Replay committed reproducers: `python scripts/fuzz_parsers.py --target
   store_span --replay tests/fixtures/fuzz/*.bin`, or the Rust runner with
   `tests/fixtures/fuzz` as its seed directory and `0` seconds.

## 3. Result

The run (2026-12-15, local, 4 CPUs, the four targets of one language in
parallel, 600 s each, RNG seed 803). Figures are the CSV's rows:

| Language | Target | Executions | Unique crash sites |
| --- | --- | ---: | ---: |
| Rust | `header` | 1,187,683,769 | 0 |
| Rust | `container_table` | 63,898,937 | 0 |
| Rust | `trailer` | 1,239,701,561 | 0 |
| Rust | `store_span` | 185,188,601 | 2 |
| Python | `header` | 56,614,649 | 0 |
| Python | `container_table` | 22,028,233 | 0 |
| Python | `trailer` | 46,455,593 | 0 |
| Python | `store_span` | 34,776,201 | 2 |

Every seed parses clean through all four targets (pinned by
`tests/test_fuzz_parsers.py`); in this run both crash sites were first hit
within the first 40,000 inputs in either language.

### F1: `block_name` reads past the end of a truncated name header

`block_name` finds `CATUnicodeString` within 64 bytes of a storage block,
checks the 6 bytes after it with a clamped slice, then indexes
`data[bi + 22]` (the `0x34` tag) and `data[bi + 23]` (the name length)
without a bounds check. When the buffer ends exactly there:

| Buffer ends at | Python | Rust |
| --- | --- | --- |
| `bi + 22` | `IndexError` at `store.py:112` | panic at `store.rs:220` |
| `bi + 23` | `IndexError` at `store.py:115` | panic at `store.rs:224` |

Minimal reproducers (committed): `tests/fixtures/fuzz/store-span-block-name-eof-at-22.bin`
(42 bytes: `34 12` + `CATStorageProperty` + `CATUnicodeString` +
`a0 02 00 00 00 00`) and `tests/fixtures/fuzz/store-span-block-name-eof-at-23.bin`
(the same plus `34`).

It reaches the shipped export path: the `geometry` part fixture
(`build_fixture("part", variant="geometry")`, 2,763 bytes) cut 22 bytes after
its first `CATUnicodeString` (2,004 bytes) makes `catpart-export` raise
`IndexError` and `fidelity-cli export` panic (exit 101), where a classified
`ExportError` or a clean "no store" is the contract. `inspect` does not call
`valid_blocks` and is unaffected. Any truncated download or partial write
that ends inside a block's name header hits it; the WASM viewer would trap.

The fix is a bounds check (`len(data) < bi + 24` -> `("", False)`) in both
twins. It changes only inputs that raise today, so corpus parity cannot
move, but it is a `src/catpart/geometry/` change that the issue rules tie to
a matching `port/src/` change and green parity runs (`scripts/fidelity_run.py`,
`scripts/wasm_parity.py`). It is left for a follow-up issue; the reproducers
above are its fixtures.

## 4. What this does NOT show

- No coverage-guided run happened. The stdlib runners have no coverage
  feedback, so the execution counts are not comparable to libFuzzer's, and
  "0 crashes" on `header`/`container_table`/`trailer` is weaker than a 1 h
  cargo-fuzz/atheris run would make it. The "1 h run report" of the issue's
  Done-when is still open.
- Only four entry points are fuzzed. The pool, facet, composite, surface,
  version and identity decoders are reached only as far as the store-span
  target goes (not at all: it stops at `locate_store`).
- Nothing about the corpus: no Dev or held-out file was read, and no L1/L2/L3
  figure moves (ADR-0001).
- The Rust and the Python runs ran one after the other, and the four targets
  of one language shared 4 CPUs; the execution counts are not a speed
  comparison.

## 5. Reopen criterion

Reopen when a cargo-fuzz or atheris run of at least 1 h per target finds a
crash outside F1, or when F1 is fixed (then the two reproducers move into a
regression test that asserts a clean parse).

## 6. Sources

- Issue #926 and the map #798 (rules for this issue).
- `src/catpart/geometry/store.py`, `port/src/geometry/store.rs`
  (`block_name`, `valid_blocks`, `locate_store`).
- `tests/fixtures_gen.py` (the seeds).
- ADR-0001, ADR-0005, ADR-0008 (`docs/adr/`).
