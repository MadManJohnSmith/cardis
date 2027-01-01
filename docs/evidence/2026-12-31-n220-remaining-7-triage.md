---
sources:
  - docs/evidence/data/n220-remaining-7.csv
  - docs/evidence/data/dyn-151-store-probes.csv
  - docs/evidence/data/early-brep-outcome.csv
  - docs/evidence/data/early-brep-census.csv
  - docs/evidence/data/ab-861e934-8fa5728-all-dev.csv
---
# N-220 / #810 remaining 7 Dev parts: e5_planar extensions, PR #1418 evaluation, and ADR-0008 triage (2026-12-31)

Tracks the 7 unrecovered Dev parts of issue #810 (`6f71ac5eba3f`, `740a5d6654eb`,
`ca047ae9ad9e`, `cab3b6f2e49a`, `d796a8d724e5`, `e0bacb7ff69e`, `e2e24efd2331`),
evaluates open PR #1418 (`locate_self_named_stores`), and records the ADR-0008
status of framed record `0x3d` on Dev part `8497f19a04c4` (`cachete_soporte_mirror.CATPart`).

## Question

1. Which of the 7 remaining `#810` parts are addressed by extending `e5_planar`
   (top-level `SPHERE`, multi-loop `CYLINDER`, and unlinked / `<4`-face bodies)?
2. Does PR #1418 (`self-named` tail locator) recover any of the 7 parts?
3. Which parts are honest ADR-0008 documented negatives, and what are their
   explicit reopen criteria?
4. What is the status of framed surface record `0x3d` on `8497f19a04c4`?

## Result

| sha12 | file | header | self_named_spans | pool_groups | early-brep framed | faces / bodies / loops | classification |
|---|---|---|---:|---:|---|---|---|
| `6f71ac5eba3f` | `CAA-Rod-Part.CATPart` | `ff8` | 0 | 0 | `True` | 124 / 21 / 128 | `framed-candidate` |
| `740a5d6654eb` | `fou.CATPart` | `ff8` | 0 | 0 | `True` | 88 / 18 / 88 | `framed-candidate` |
| `ca047ae9ad9e` | `CAAPriPocket.CATPart` | `dual-catalog` | 1 | 0 | `True` | 9 / 4 / 9 | `framed-candidate` |
| `cab3b6f2e49a` | `CAAMaiUdfForMfgHoleInstance.CATPart` | `dual-catalog` | 1 | 0 | `False` | 0 / 0 / 0 | `documented-negative` |
| `d796a8d724e5` | `HEA120.CATPart` | `ff8` | 0 | 0 | `True` | 3 / 3 / 3 | `framed-candidate` |
| `e0bacb7ff69e` | `CAAMaiToolPathCustomization.CATPart` | `ff8` | 0 | 0 | `False` | 62 / 19 / 70 | `documented-negative` |
| `e2e24efd2331` | `CAAMaiUdfForMfgHoleTemplate.CATPart` | `ff8` | 0 | 0 | `False` | 0 / 0 / 0 | `documented-negative` |

### 1. `e5_planar` extensions (Python and Rust 1:1 parity)

Three structural gaps identified in [c810-early-brep](2026-12-21-c810-early-brep.md)
are implemented in both `src/catpart/geometry/e5_planar.py` and
`port/src/geometry/e5_planar.rs`:

- **Top-level `SPHERE` (`0xCB`) faces** (targeting `740a5d6654eb` / `fou.CATPart`,
  which carries `0x0cb:1`): accepted in face and edge decoding, validated via the
  existing sphere basis and fillet-edge checks, and triangulated through the
  existing fillet-patch / 1-step fallback path.
- **Multi-loop `CYLINDER` (`0xC9`) faces** (targeting `6f71ac5eba3f` /
  `CAA-Rod-Part.CATPart`, which has 124 faces / 128 loops / 15 cylinders):
  accepted with `len(loop_ids) >= 1`, projected to `(u, v)`, shifted by `2*pi`
  periods to align hole loops inside the outer loop, triangulated via the
  existing multi-loop ear-clipper (with rotation fallback for collinear UV
  edges), and guarded by the existing radial tolerance and arc-step width limit.
- **Unlinked bodies and `<4`-face closed bodies** (targeting `d796a8d724e5` /
  `HEA120.CATPart`, which has 3 faces, 3 bodies, 3 loops, and 0 `0x201` LINK
  records): allows `1 <= len(face_ids) <= MAX_FACES`, falls back to scanning
  valid `BODY` records when no `LINK` records are present, and checks total
  mesh vertices (`all_vertex_ids + mid_points >= 4`).

All three extensions are verified with synthetic closed-solid unit tests in
both Python (`tests/test_e5_planar.py`) and Rust (`port/src/geometry/e5_planar.rs`)
with byte-exact PLY parity between `catpart-export` and `fidelity-cli`.

### 2. Evaluation of open PR #1418 (`locate_self_named_stores`)

From `docs/evidence/data/dyn-151-store-probes.csv`, only 2 of the 7 remaining
`#810` parts carry a self-named span:

- `ca047ae9ad9e` (`CAAPriPocket.CATPart`): `self-named:CATIA@59882`,
  `pool_groups=0`, `vrec_hits=0`, `node_records=0`, `bag_tokens=0`, `point_run=3`.
- `cab3b6f2e49a` (`CAAMaiUdfForMfgHoleInstance.CATPart`): `self-named:CATIA@13506`,
  `pool_groups=0`, `vrec_hits=0`, `node_records=0`, `bag_tokens=0`, `point_run=93`.

Because both self-named spans have zero pool groups, zero vertex records, zero
node records, and zero bag tokens, PR #1418's `locate_self_named_stores` alone
is not expected to recover either part without a new geometry payload law.
Live Dev A/B confirmation on the corpus machine is still required.

### 3. ADR-0008 documented negatives and reopen criteria

Three parts are classified as ADR-0008 `documented-negative`:

- `e0bacb7ff69e` (`CAAMaiToolPathCustomization.CATPart`): `ff8`,
  `self_named_spans=0`, `early-brep` `framed=False` (`1181` records in
  `CATTTRSCont` ending in `bad-record`), `pool_groups=0`.
  **Reopen criterion**: a new framing law recovers the partial `CATTTRSCont`
  `b3 00` chain, or another container exposes valid B-rep/tessellation.
- `cab3b6f2e49a` (`CAAMaiUdfForMfgHoleInstance.CATPart`): `dual-catalog`,
  `self-named:CATIA@13506` with `pool_groups=0`, no `b3 00` chain.
  **Reopen criterion**: a new geometry payload law decodes the self-named
  `CATIA` span, or another container exposes B-rep/tessellation records.
- `e2e24efd2331` (`CAAMaiUdfForMfgHoleTemplate.CATPart`): `ff8`,
  `self_named_spans=0`, `pool_groups=0`, no `b3 00` chain.
  **Reopen criterion**: a new container locator bounds a geometry store with a
  pinned payload law.

### 4. Framed surface record `0x3d` on `8497f19a04c4` (ADR-0008 open)

In [dyn-902](2026-12-22-dyn-902-framed-brep-census.md), framed surface class
`0x3d` is explicitly unmeasured ("`0x3d` is under no face of the form with ids
here, so it stays open"). Because no corpus binaries are present in this
sandbox, `0x3d` cannot be measured on `8497f19a04c4` (`cachete_soporte_mirror.CATPart`)
here. Per ADR-0008 and the fail-closed invariant, no speculative `0x3d` decoder
was guessed or added; `0x3d` remains honestly open pending byte-level
measurement on `8497f19a04c4` on the corpus machine.

## Reproduce

```sh
python scripts/triage/n220_remaining_7.py --check
```

## What this does NOT show

- Live Dev corpus L2 pass/fail outcomes for `6f71ac5eba3f`, `740a5d6654eb`,
  `d796a8d724e5`, `ca047ae9ad9e`, or `8497f19a04c4`: no CATIA corpus binaries
  exist in this sandbox, so all real-part outcomes must be confirmed by running
  `scripts/agents/ab_run.py` on the corpus machine.
- A measured binary layout for framed surface class `0x3d` on `8497f19a04c4`.
