---
sources:
  - docs/evidence/data/dyn-881-n480-export-failed-l2-exact-side.csv
---

# dyn-881: `export-failed` (29 parts) is the L2 problem seen from the exact side (2026-12-19)

Issue [#881](https://github.com/MadManJohnSmith/catpart-parser/issues/881) (N-480), parent #836, map #798.

## Question

The 29 Dev parts classified in the exact-STEP runner as `X/other/export-failed`
(`emitter_refused`, primary cause `export-failed:*`) are reported from the
exporter's side as `missing-geometry-store` (19) or `empty-geometry-store`
(10). Issue #881 asks whether, seen from the exact-STEP side, these are an
emitter problem or the same L2 problem. They are the same L2 problem: all 29
fail L2 (`dyn-129` census, `l2_status=fail`) and the exact emitter refuses them
with the identical store-level refusal, so no STEP is ever produced and no
emitter/validator stage is reached.

## Method

Read-only join, no scan and no `src/` change. For each of the 29 sha12 listed
in issue #881:

- `manifests/corpus-manifest.csv` resolves sha12 to full sha256 and `local_path`;
- `docs/evidence/data/dyn-129-census.csv` gives L2 status, error class and
  disposition;
- `docs/evidence/data/n401-dev-parts.csv` gives the exact-STEP runner status,
  primary cause and refusal.

Result CSV: `docs/evidence/data/dyn-881-n480-export-failed-l2-exact-side.csv`.

## Result

All 29 rows are `emitter_refused` with primary cause `export-failed:*`, and all
29 are L2 failures:

| Exact-side refusal family | Parts |
|---|---:|
| `missing-geometry-store` | 19 |
| `empty-geometry-store` | 10 |

L2 disposition (dyn-129): `store-ausente` 25, `stub` 4. No row reaches
`exact_ok`, `validation_failed` or `error`; the refusal is raised before the
emitter builds any geometry, so these 29 are not an exact-STEP regression and
not an emitter gap. They are owned by #806 (the L2 store-missing/empty
families) and this issue closes when #806 closes. No tolerance, rule or
threshold changed (ADR-0006, ADR-0007); negative result committed per
ADR-0008.
