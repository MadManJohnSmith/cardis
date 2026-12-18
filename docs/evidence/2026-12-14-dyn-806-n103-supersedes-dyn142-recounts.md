# dyn-806: N-103 supersedes rows of the dyn-142 recount chain (2026-12-14)

Issue #802.

## Question

N-103 (#802) puts `magic-v5-cfv2` before `header-dword-below-file-size` in
`src/catpart/fitness/invariants.py` (`INVARIANTS`), as dyn-142 proposed. The
dyn-142 recount chain (dyn-178, dyn-282, then dyn-398 through dyn-802)
re-derives the old order from the live module, so its committed checks CSVs
stop regenerating. Which rows change, exactly, and can the chain keep
checking everything else without rewriting a committed CSV
(`docs/evidence/data/**` is add-only) or switching any check off?

## Method and reproduce

Inputs: the 34 pre-N-103 checks CSVs of the chain, read byte for byte, and
the exact N-103 delta written out in the builder (`DELTAS`):

- K031, K061, K075, K089, K103 (the 5 Dev files without the `V5_CFV2`
  magic): the first failing invariant goes from
  `header-dword-below-file-size: ...` to `magic-v5-cfv2: magic ... is not 'V5_CFV2'`;
- K110 ("header-dword check precedes magic check (defect candidate)"):
  `True` -> `False`;
- dyn-178 C139 (line of the header-dword `INVARIANTS` entry, cited by
  dyn-142 as 139): `139` -> `140`.

Three recounts (dyn-398, dyn-433, dyn-467) rebuild the dword error by hand
instead of calling the invariants, so only their K110 moves.

`scripts/triage/build_dyn806_n103_supersedes_dyn142_recounts.py` copies each
pre-N-103 CSV into
`docs/evidence/data/dyn-806-n103-supersedes-dyn142-recounts/` (same file
name), rewriting only the delta rows: `observed` takes the post-N-103 value
and `result` becomes `SUPERSEDED (N-103, #802)`, the same convention as the
chain's existing `SUPERSEDED (dyn-169, 162a43a)` row. It refuses a delta row
that is not the pre-N-103 `MATCH`, and copies every other line verbatim. The
ledger `docs/evidence/data/dyn-806-n103-supersedes-dyn142-recounts.csv` and
the table under Result record the sha256 of both files, so `--check` fails if
a pre-N-103 CSV changes by one byte.

The recount scripts themselves now write and `--check` the superseding copy:
each marks its own regenerated N-103 rows with `supersede()` (only a row that
is exactly the post-N-103 value with `MISMATCH` is relabelled; any other drift
still fails), and compares with its predecessor's pre-N-103 publication after
`as_published()` maps those rows back. The two checks are independent: the
builder derives the copies from the old CSVs plus the delta, the recounts
regenerate them from primary inputs and the live module, and both must agree
byte for byte (the 34 `tests/test_dyn*_recount.py` pins).

```sh
python scripts/triage/build_dyn806_n103_supersedes_dyn142_recounts.py
python scripts/triage/build_dyn806_n103_supersedes_dyn142_recounts.py --check
```

## Result

<!-- dyn-806:result-table:begin (written by the builder from the CSV; do not edit) -->
| recount CSV (pre-N-103, unchanged) | superseded rows | pre-N-103 sha256 (12) | superseding sha256 (12) |
|---|---|---|---|
| `dyn-178-dyn142-recount-checks.csv` | C139 | `55b854532e39` | `5291b7ef7703` |
| `dyn-282-dyn142-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `c06eb223d188` | `ed837162ae66` |
| `dyn-398-dyn282-recount-checks.csv` | K110 | `f7dbb289b2ab` | `2b5fb21368a9` |
| `dyn-417-dyn398-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `ac3f1c496657` | `18cdddfd073a` |
| `dyn-433-dyn417-recount-checks.csv` | K110 | `25b0ed41b5ad` | `a4d8a37ebc93` |
| `dyn-448-dyn433-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `81380faaf861` | `23c39a43394d` |
| `dyn-467-dyn448-recount-checks.csv` | K110 | `fa05a8a4f447` | `f0f6ab771a1a` |
| `dyn-482-dyn467-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `3ca839548e42` | `d0ed60070820` |
| `dyn-491-dyn482-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `a7d07da9c1cf` | `f3bb958f2ae1` |
| `dyn-499-dyn491-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `8e4d16516008` | `2309556d3d27` |
| `dyn-519-dyn499-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `0b330ae07112` | `de9206fcab63` |
| `dyn-536-dyn519-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `40e667480018` | `78edb46d771b` |
| `dyn-549-dyn536-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `59a4cdd8d204` | `0b0207737451` |
| `dyn-557-dyn549-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `0a123819df72` | `3dbbbcecc6e8` |
| `dyn-566-dyn557-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `304d7dfae1a3` | `d51dcc715195` |
| `dyn-578-dyn566-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `297ddfe300fd` | `ab026ab7f55c` |
| `dyn-593-dyn578-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `304d7dfae1a3` | `d51dcc715195` |
| `dyn-602-dyn593-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `ffcac0c6bad3` | `d043e49ebcab` |
| `dyn-614-dyn602-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `304d7dfae1a3` | `d51dcc715195` |
| `dyn-625-dyn614-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `740f1fe7a5cd` | `34d525171887` |
| `dyn-642-dyn625-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `f6985c3a4a81` | `06af85f0e5dc` |
| `dyn-657-dyn642-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `647755bcd9c8` | `5db7fddf7717` |
| `dyn-670-dyn657-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `fb110e781435` | `bc2fa412b464` |
| `dyn-684-dyn670-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `d4e295afad9a` | `0eab85070773` |
| `dyn-694-dyn684-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `6a32bf9f0c2b` | `0fcf563bed20` |
| `dyn-706-dyn694-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `c54a132185c3` | `9752fd24211c` |
| `dyn-716-dyn706-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `6260e72e8243` | `1ece5515df88` |
| `dyn-726-dyn716-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `751b90778ff4` | `a34010f3df34` |
| `dyn-750-dyn726-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `98be6cc88773` | `d552a5e3edc6` |
| `dyn-759-dyn726-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `699f56b12663` | `362b5e799654` |
| `dyn-780-dyn759-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `dfc96c1fb1b6` | `8aeba2713486` |
| `dyn-790-dyn750-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `bbfcac37e5c3` | `343e11270ec2` |
| `dyn-796-dyn780-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `a72f08f5a440` | `79d944856b0c` |
| `dyn-802-dyn790-recount-checks.csv` | K031, K061, K075, K089, K103, K110 | `437bed11464d` | `bacb9fba0b40` |
<!-- dyn-806:result-table:end -->

34 checks CSVs superseded, 184 rows in all: 30 CSVs with the six K rows
(180), 3 with K110 alone, dyn-178 with C139. No other row of any CSV changes,
and no pre-N-103 CSV is edited. All 32 `--check` recounts of the chain stay
registered as `green` in `scripts/triage/checks.toml` and pass against the
superseding copies; reverting N-103 makes them fail again (the regenerated
rows no longer match the copies).

## What this does NOT show

- No figure of the chain changes: the L1 headline (1745/1751 on the pinned
  report) and every per-file classification are untouched; only which
  invariant is reported first for the 5 non-CATIA files, and the "defect
  candidate" row that described the old order, move.
- It is not a fitness run. The pinned report keeps the pre-N-103 error
  strings; only the owner's next fitness run records the new ones
  (ADR-0001/ADR-0003).
- It does not re-validate the chain's other claims; those rows are carried
  over byte for byte and are rechecked by the recounts as before.

## Reopen criterion (ADR-0008)

Reopen if `INVARIANTS` changes order again, if a recount of the chain
regenerates a row outside the delta, or if a later fitness report pins the
post-N-103 error strings (the chain's expected values would then move and
these copies would be superseded in turn, by a new dated note).

## Sources

- `docs/evidence/data/dyn-806-n103-supersedes-dyn142-recounts.csv` (generated)
- `docs/evidence/data/dyn-806-n103-supersedes-dyn142-recounts/` (generated, 34 CSVs)
- `scripts/triage/build_dyn806_n103_supersedes_dyn142_recounts.py`
- `docs/evidence/2026-12-12-dyn-142-l1-fails.md`
- `src/catpart/fitness/invariants.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #802
