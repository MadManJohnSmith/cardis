---
sources:
  - docs/evidence/data/dyn-151-store-probes.csv
  - docs/evidence/data/early-brep-outcome.csv
  - docs/evidence/data/dyn-881-n480-export-failed-l2-exact-side.csv
---
# Issue #810 — Unknown-Version Store Probes and ADR-0008 Evidence Note

- **Date:** 2026-12-27
- **Issue:** `#810` (unknown-version `CATPart` parts remaining in the L2 queue)
- **Policy:** [ADR-0008 — Honest Negative-Evidence Policy](../adr/0008-honest-negative-evidence-policy.md)
- **Related note:** `docs/evidence/2026-12-23-dyn-910-l2-parts-left.md`

## Question

Which of the seven unknown-version `CATPart` files from `B31CAADoc` in the `#810` L2 queue have located self-named spans or length-framed `CATPrtCont` records in the committed probe CSVs, and what remains unverified without corpus binaries?

## Result

Across the committed CSVs (`dyn-151-store-probes.csv`, `early-brep-outcome.csv`, and `dyn-881-n480-export-failed-l2-exact-side.csv`), the seven `#810` `B31CAADoc` parts without a `CATStdCont` geometry store record the following probe results:

| `sha12` | Path (`B31CAADoc`) | `header_family` | `blocks_probed` | `located_sources` (`dyn-151`) | `self_named_spans` | `early-brep` (`framed` / `decoded`) | `dyn-151` geometry signals (`pool`/`vrec`/`node`/`bag`/`point_run`) | `l2_error_class` / disposition |
| --- | --- | --- | ---: | --- | ---: | --- | --- | --- |
| `6f71ac5eba3f` | `sample/CAAAnalysisInterfaces.edu/CNext/reffiles/CAA-Rod-Part.CATPart` | `ff8` | 4 | `outer:trimmed` | 0 | `True` / `False` | `0 / 0 / 0 / 0 / 3` (`point-run`) | `missing-geometry-store` (`store-ausente`) |
| `740a5d6654eb` | `sample/CAAAssemblyUI.edu/CNext/resources/graphic/fou.CATPart` | `ff8` | 2 | `outer:trimmed` | 0 | `True` / `False` | `0 / 0 / 0 / 0 / 4` (`point-run`) | `missing-geometry-store` (`store-ausente`) |
| `ca047ae9ad9e` | `online/CAAScdPriUseCases/samples/CAAPriPocket.CATPart` | `dual-catalog` | 8 | `self-named:CATIA@59882;outer:shipped` | 1 | `True` / `False` | `0 / 0 / 0 / 0 / 3` (`point-run`) | `empty-mesh` (`no-e5-geometry`) |
| `cab3b6f2e49a` | `sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiUdfForMfgHoleInstance.CATPart` | `dual-catalog` | 10 | `self-named:CATIA@13506;outer:trimmed` | 1 | _(not in table)_ | `0 / 0 / 0 / 0 / 93` (`point-run`) | _(blank)_ (`no-e5-geometry`) |
| `d796a8d724e5` | `online/CAAScdStrUseCases/samples/HEA120.CATPart` | `ff8` | 9 | `outer:trimmed` | 0 | `True` / `False` | `0 / 0 / 0 / 0 / 1` (`none`) | `missing-geometry-store` (`store-ausente`) |
| `e0bacb7ff69e` | `sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiToolPathCustomization.CATPart` | `ff8` | 8 | `outer:trimmed` | 0 | `False` / `False` | `0 / 0 / 0 / 0 / 2` (`none`) | `missing-geometry-store` (`store-ausente`) |
| `e2e24efd2331` | `sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiUdfForMfgHoleTemplate.CATPart` | `ff8` | 9 | `outer:trimmed` | 0 | _(not in table)_ | `0 / 0 / 0 / 0 / 13` (`point-run`) | _(blank)_ (`no-e5-geometry`) |

## What Was Tested vs. What Remains Unknown

1. **Secondary store-recovery probe (`store.locate_self_named_stores` / `TAIL_LAW_SELF_NAMED = "self-named"`):**
   - `export.py` and `port/src/geometry/export.rs` now run a fail-closed secondary store-recovery pass after `CONTAINER_OTHER` (`locate_other_stores`) that probes every valid block region for a self-named-tail (`CB0001..CB__END`) catalog whose trailer carries the block's own name (`CATIA`, etc.).
   - A candidate self-named span is adopted **only** if `_export_store` / `export_store` succeeds and produces a valid mesh; otherwise the pass continues and preserves the honest `missing-geometry-store` refusal (or the existing `empty-mesh` / primary failure).
   - In `dyn-151-store-probes.csv`, two of the seven parts (`ca047ae9ad9e` and `cab3b6f2e49a`) carry `header_family=dual-catalog` with `self_named_spans=1` (`self-named:CATIA@59882` and `self-named:CATIA@13506`), though both had `pool_groups=0, vrec_hits=0, node_records=0, bag_tokens=0` under the `dyn-151` scan. The other five parts (`6f71ac5eba3f`, `740a5d6654eb`, `d796a8d724e5`, `e0bacb7ff69e`, `e2e24efd2331`) have `self_named_spans=0` and `header_family=ff8`.
2. **Framed B-rep adapter (`framed_brep.decode`):**
   - Four of the seven parts (`6f71ac5eba3f`, `740a5d6654eb`, `ca047ae9ad9e`, `d796a8d724e5`) are recorded in `early-brep-outcome.csv` as `framed=True, decoded=False` (they have length-framed records in `CATPrtCont` that `early_brep` did not decode).
   - `export.py` and `port/src/geometry/export.rs` now invoke `framed_brep.decode` immediately after `early_brep.decode` before entering store recovery, so any of those parts whose `CATPrtCont` frames match the planar/cylindrical framed B-rep law will be picked up automatically on the next corpus run without weakening any refusal.
   - `e0bacb7ff69e` has `framed=False, decoded=False` in `early-brep-outcome.csv`.
3. **What the committed detectors do *not* discriminate (ADR-0008):**
   - Every row in `dyn-151-store-probes.csv` records `verdict=probado-sin-geometria` with the explicit caveat: *"whether geometry lives in a container no committed locator bounds: every valid block was probed with the shipped law, the self-named-tail law and the outer-wrapper law; no validated span with payload is not proof that the part has no shape."*
   - In particular, `CAAPriPocket.CATPart`, `HEA120.CATPart`, `CAA-Rod-Part.CATPart`, and `fou.CATPart` have `CATPrtCont` / `CGMGeom` / `CATSeeBodyCont` / `CATCGRCont` blocks whose internal serialization format (or non-planar/non-cylindrical framed B-rep records, or `ff8` outer-wrapper payload layout) is not yet fully decoded by any committed extractor. Absence of a decoded mesh from the committed probes is **not** proof that these parts lack solid geometry.

## Verdict and Reopen Criteria (ADR-0008)

- **Current status:** Kept honest (`missing-geometry-store` or `empty-mesh` unless recovered by `framed_brep.decode` or `locate_self_named_stores` on a full corpus run). No silent fallback, no synthetic geometry, and no claim that any of the 7 parts are empty.
- **Reopen criteria:** Reopen `#810` for any of these 7 parts when:
  1. A corpus run with `framed_brep.decode` + `locate_self_named_stores` reports which of the 4 `framed=True` parts (`6f71ac5eba3f`, `740a5d6654eb`, `ca047ae9ad9e`, `d796a8d724e5`) still fail framed B-rep decoding and why (e.g., unsupported surface/curve class in `CATPrtCont` or `CGMGeom`), **or**
  2. A new container/block law is observed for the `ff8` outer-trimmed wrapper or `CGMGeom`/`CATSeeBodyCont`/`CATCGRCont` streams that produces validated geometry on at least one of the remaining parts.
