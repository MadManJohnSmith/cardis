---
sources:
  - docs/evidence/data/l2-dev-eeeea07c-fails.csv
  - docs/evidence/data/dyn-945-l2-dev-left.csv
---
# L2 on the Dev parts, `main` `eeeea07c`, part by part

Issue #806. Not an official figure: the sample is the Dev parts that could be
fetched on the measuring machine.

## Method

`scripts/agents/ab_side.py run --level l2` on the checkout, over the 1,319 of
1,381 Dev parts whose file matched the manifest sha256. The other 62 are all in
`Apoloo13/ASE_III`, whose `main` no longer serves those bytes.

## Result

1,238 [derived: 1319 - 81] pass, 81 fail ([rows](data/l2-dev-eeeea07c-fails.csv)). Every failing part
is already a row of [dyn-945](2026-12-31-dyn-945-l2-dev-left.md); no part fails
that was not listed there.

| dyn-945 verdict | detail | parts |
|---|---|---:|
| negative, already credited | `empty-mesh` | 54 |
| negative, already credited | `empty-geometry-store` | 15 |
| negative, already credited | `missing-geometry-store` | 6 |
| negative, new here | `missing-geometry-store` | 1 |
| open | `missing-geometry-store` | 5 |

Two rows of dyn-945 no longer fail: `ca047ae9ad9e` (fixed there) and
`8497f19a04c4` (open there, meshed since by #1734).

The 5 open parts are `6f71ac5eba3f`, `740a5d6654eb`, `cab3b6f2e49a`,
`e0bacb7ff69e` and `e2e24efd2331`; where each one stops is in dyn-945.

## What this does NOT show

- Nothing about the 62 parts that were not fetched.
- The negatives of dyn-945 were not proven again; only the failing status was
  measured.
