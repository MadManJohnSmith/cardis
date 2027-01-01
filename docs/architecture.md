# How it's built

The layout of the repository, how the Python reader and the browser port stay
in step, and the rules behind every published figure.

Two implementations are kept in lockstep by the fidelity harness: the Python
reference (`src/catpart/`) and the Rust → WASM port (`port/`) that powers the
browser viewer. Changes to the geometry decoder land in both, with green
parity.

| Path | Contents |
|---|---|
| `src/catpart/` | Python reference implementation and the unified `cardis` CLI (`inspect`, `export`, `render`, `describe`, `diff`, `assembly`, `properties`) |
| `port/` | Rust → WASM port powering the browser viewer (toolchain pinned in `port/rust-toolchain.toml`) |
| `site/` | Project site, evidence pages and the browser viewer, published to the `gh-pages` branch |
| `docs/` | Format docs, ROADMAP, ADRs, specs, dated evidence notes |
| `fitness/` | `history.jsonl` + per-run reports (append-only) |
| `manifests/` | Corpus manifest CSV (metadata only, no corpus bytes) |
| `scripts/` | Triage scripts, fitness publication, acceptance runners, `check.sh` |
| `tests/` | Python test suite (corpus-free in CI) |

## Assembly pipeline diagram

```mermaid
flowchart TD
    subgraph Ingestion["1. Multi-File Ingestion (Browser)"]
        ZIP[".zip archive"] --> CAT["Virtual File Catalog"]
        DIR["Folder drop"] --> CAT
        FILES[".CATProduct + .CATParts"] --> CAT
    end

    subgraph RustWasm["2. Rust WASM Pipeline (port/src/product)"]
        PROD[".CATProduct binary"] --> FRAME["Framing & Pool Scanner\n(fe 7c 02 scanner)"]
        FRAME --> PAIR["Pairing Engine\n(PartNumber, InstanceName)"]
        PROD --> TRANS["Transform Decoders\n(129B / 81B / R15 records)"]
        TRANS --> BIND["Binding Engine\n(sequential 1:1 / proxy)"]
        PAIR --> WASM["WASM Boundary\n(decode_product_structure)"]
        BIND --> WASM
    end

    subgraph ViewerScene["3. In-Browser 3D Scene Graph (Three.js)"]
        CAT --> STEM["Case-Normalized Stem Matcher"]
        WASM --> STEM
        STEM --> CACHE["Geometry Cache\n(Unique Part Allocation)"]
        CACHE --> INST["3D Instancing Nodes\n(Shared GPU Buffers)"]
        INST --> EXP["Exploded View Transform"]
        EXP --> CANVAS["WebGL Canvas Scene"]
    end

    subgraph Classification["4. UI Tree & Anti-Masking Invariant"]
        STEM --> CLAS{"Instance Status"}
        CLAS -->|Uploaded + Decoded Transform| PLACED["Placed (Spatial T)"]
        CLAS -->|Uploaded + No _Position| IDENT["Identity (Origin Default)"]
        CLAS -->|Part Not Uploaded| UNRES["Unresolved Part (Preserved in Tree)"]
        CLAS -->|Undecodable Transform| UNDEC["Undecodable (Classified, NOT Origin)"]
        PLACED --> TREE["Assembly Tree & 4-State Tallies"]
        IDENT --> TREE
        UNRES --> TREE
        UNDEC --> TREE
    end
```



## Our method

- **Corpus-driven.** Fitness is the share of the corpus that parses cleanly
  (L1), plus the L2 geometry-sanity share of parts whose export is sane
  (non-empty manifold mesh, finite bounding box; closed-volume-where-expected
  is reported as a component, not gated). Metrics move only through an
  accepted no-regret fitness run (ADR-0001).
- **Evidence-driven.** Every structural claim is tied to concrete byte ranges
  and file digests. Negative findings are recorded too, as dated evidence
  notes with their CSVs.
- **Interop-only reverse engineering.** We document observed structures; no
  proprietary code is redistributed. See [Legal](../README.md#legal).
