# N-602: pre-R15 version law in the Rust port, Dev parity (dyn-807, 2026-12-14)

Issue [#899](https://github.com/MadManJohnSmith/catpart-parser/issues/899).
`src/catpart/version.py` has two laws: law 1, the CNEXTINFOS-anchored
marker, and law 2, the pre-R15 forms (`prer15_candidates`, called by
`detect_version_with_window` only after law 1 fails over both windows).
`port/src/version.rs` had law 1 only. This change ports law 2
(`prer15_candidates`, the same 8 KB then 64 KB window order) and measures
`detected_version` on both sides over the local Dev corpus.

This is a local measurement, not a fitness row. It does not replace the
owner's fitness run (ADR-0003) and moves no L1/L2/L3 scalar (ADR-0001).

## Question

1. On how many Dev files does law 2 decide the version?
2. Is `detected_version` identical between Python and Rust on every Dev
   file once law 2 is ported?

## Method and reproduce

- Manifest rows filtered to `split == dev` before any path is built. No
  held-out file was opened, decoded or downloaded (ADR-0005).
- 1,751 Dev rows; 1,744 are present under the local corpus root and were
  measured. The 7 absent rows are `.CATProduct` files (`status =
  not-measured` in the CSV).
- Python side: `catpart.cli.build_inspect_report`, in process. Rust side:
  the shipped inspect seam, `fidelity-cli inspect` (release build). Both
  documents are compared whole (parsed-JSON equality, the L1 slice of
  `scripts/fidelity_run.py`) and on `detected_version` alone.
- Law attribution: a Python result with an `SP` suffix is law 1 (law-1
  tokens always carry SP/HF; law-2 tokens never do), a bare `V5Rnn` is
  law 2, `unknown` is neither.
- Baseline: the same comparison with a `fidelity-cli` built from the base
  commit's `port/src/version.rs` (law 1 only), columns `baseline_*`.

```
cd port && cargo build --locked --release --bin fidelity-cli && cd ..
PYTHONPATH=src python scripts/triage/version_parity_dev.py \
    --corpus-root <dir holding corpus/...> \
    --port-bin port/target/release/fidelity-cli \
    --baseline-bin <fidelity-cli built from the base commit> \
    --out docs/evidence/data/dyn-807-n602-version-parity-dev.csv
```

Script: `scripts/triage/version_parity_dev.py`. Data:
`docs/evidence/data/dyn-807-n602-version-parity-dev.csv` (one row per
Dev manifest row).

## Result

Measured on 1,744 of 1,751 Dev files.

| Law that decides (Python) | Parts | Products | Total |
|---|---:|---:|---:|
| law 1, CNEXTINFOS marker | 1,141 | 259 | 1,400 |
| law 2, pre-R15 forms | 178 | 81 | 259 |
| neither (`unknown`) | 62 | 22 | 84 |
| refused by both sides (inspect refusal) | 0 | 1 | 1 |

| Comparison | Before (law 1 only) | After (law 1 + law 2) |
|---|---:|---:|
| `detected_version` equal | 1,485 / 1,744 | 1,744 / 1,744 |
| whole inspect document equal | 1,485 / 1,744 | 1,744 / 1,744 |

All 259 baseline mismatches are law-2 files, and each one is a match
after the change. The 240 Dev parts without a marker in
`docs/evidence/2026-11-29-l2-by-version-quality-draft.md` are the
178 + 62 parts above (law 2 or neither).

Law-2 releases (Python and Rust agree on every one): V5R8 6, V5R9 28,
V5R10 46, V5R11 21, V5R12 24, V5R13 71, V5R14 37, V5R15 25, V5R21 1.
The R15 and R21 values are what the leftmost-token rule of the Python
reference returns on files with no CNEXTINFOS line; this change ports the
rule as it is and does not judge it.

The CSV's 259 `law = prer15` rows are the law-2 parity set. The Rust unit
tests in `port/src/version.rs` pin the same synthetic cases as
`tests/test_version.py` and the census selftest of
`scripts/triage/prer15_version_census.py`, so CI covers law 2 without the
corpus.

## What this does NOT show

- The 7 absent Dev `.CATProduct` files were not measured.
- The committed WASM bundles (`port/pkg/`, `site/viewer/pkg/`) were not
  rebuilt: they are frozen paths. Until the owner refreshes them, the
  viewer's `decode_inspect` still reports `unknown` on law-2 files: with
  the committed `site/viewer/pkg`, `decode_inspect` gives the Python
  `detected_version` on 1,485 of 1,744 files; with a bundle built from
  this change (`wasm-pack build --target web --release` to a check dir
  outside `pkg/`, not committed) it gives it on 1,744 of 1,744.
  `scripts/wasm_parity.py` compares the export summary, which carries no
  `detected_version`, so it does not see this.
- `port/src/product` reads `detect_version` for its own document; its
  Python twin (`catpart.fixtures_assembly.read_product_structure`) uses a
  different regex. That drift predates this change and is not measured
  here.
- No held-out file was measured.

## Reopen criterion (ADR-0008)

Reopen if a Dev file is added whose `detected_version` differs between
`build_inspect_report` and `fidelity-cli inspect`, or if either side's
version law changes without the other.

## Sources

- `src/catpart/version.py`
- `port/src/version.rs`
- `docs/evidence/2026-11-29-phase4-fidelity-and-laws.md`
- `docs/adr/0008-honest-negative-evidence-policy.md`
