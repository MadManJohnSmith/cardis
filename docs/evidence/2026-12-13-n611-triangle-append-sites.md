# N-611: every site that appends to an exported triangle list (2026-12-13)

Issue [#903](https://github.com/MadManJohnSmith/catpart-parser/issues/903),
part of #79. A read-only inventory: no code changed, no metric moved, no
tolerance touched. Dev only; no held-out file was opened (ADR-0005).

Line numbers are at `main @ c4509406` (the issue pins `680a5631`; the
function name is authoritative). Python is `src/catpart/geometry/`, Rust is
`port/src/geometry/`.

## How each row is classified

`export.py` never refuses a not-manifold mesh at the end of a route. Each route computes
`mesh.mesh_stats(triangles)` once at the end (`export.py`, e.g. L642, L778,
L899, L1016, L1142, L1444, L1610; `export.rs` L663, L828, L975, L1117,
L1759, L1961) only to fill `summary.mesh.manifold`, which the L2 gate
(`src/catpart/fitness/runner.py::_score_export`) fails as `not-manifold`. That final
report is not counted as a guard below: it makes an over-use visible, it
does not prevent it.

| Code | Meaning |
|---|---|
| **G** | guarded by `EdgeGuard.admit`: the unit is appended only when no undirected edge goes past two uses |
| **R** | re-checked by `mesh_stats(...).manifold`: a not-manifold list is refused, or replaced by the previous emission |
| **R\*** | re-checked, but only second chances run on a fail: when none adopts, the not-manifold list is exported |
| **D** | concatenation of units that were already G or R, at a new index offset (`base = len(points)`). `mesh_stats` keys edges on indices, so disjoint index ranges share no edge and cannot create an over-use |
| **N** | neither: no `admit` and no `mesh_stats` look before the list is exported |

## Table

| # | Site (Python) | Site (Rust) | What it appends | Class |
|---|---|---|---|---|
| 1 | `facets._decode_soup` L389 (appends L426, L442) | `facets::decode_soup` L564 (L585, L603) | clean-store soup: every 0x4c fan and strip loop of every record | **N** |
| 2 | `composite._triangulate.emit` L1880, admit arm (L1904, L1918) | `EmitCtx::emit` L2014 (L2057, L2074) | short-record primary loops the guard admits | G |
| 3 | `composite._triangulate.emit`, primary keep arm (L1916-L1918: refused, area > 1 % of `seam_area`, `guard.fold` then append) | `emit` L2071-L2074 | a refused large primary loop, kept on purpose (pinned by N-610, fixture `primary-keep-fin`) | R\* in `decode_composite_store` (row 12-15); **N** on the record-set pilot (row 20) |
| 4 | `composite._triangulate.emit`, sliver arm (L1905-L1909) | `emit` L2058-L2062 | nothing: a refused loop <= 1 % of the store area is dropped | n/a |
| 5 | `composite._triangulate.emit`, relist-skip arm (L1911-L1915) | `emit` L2064-L2068 | nothing to the list: the loop goes to `kept_tris`; the candidate is adopted only through row 14 (fixture `primary-keep-relist`) | R |
| 6 | `composite._triangulate`, extended records (L1976, L1988, append L1990) | `triangulate` L2179-L2186 | one extended-header record as a whole | G |
| 7 | `composite._triangulate`, T3 relaxed loops (L2042-L2043) | `triangulate` L2244-L2245 | 0x41/0x44 relaxed loops | G |
| 8 | `composite._e0b_dup_pin` L1639 (guard seeded from the whole emission L1704, admit L1752, append L1755); merged in `decode_composite_store` single-rep L3169, raw-array path discards it (L4129) | `e0b_dup_pin` L2865 (L2883, L2939); merged `decode_store_once` L4035 | welded curve-entry loops | G |
| 9 | `composite._decode_per_rep` L3378 (rep merge L3572, weld merge L3623) | `decode_per_rep` L2473 (L2669, L2741) | each rep's `_triangulate` output, then each rep's welded loops, at the rep's point base | D (each rep's own rows 2-8) |
| 10 | `composite._decode_mixedwrite` L4531 (L4733, L4779) | `decode_mixedwrite` L5069 (L5305, L5376) | same as row 9 for the mixed-write reps | D |
| 11 | `composite._decode_raw_array` L4076 (`_triangulate` L4115) | `decode_raw_array_path` L4382 (L4430) | one `_triangulate` output, no weld | rows 2-7 |
| 12 | `decode_composite_store` seam gate L2837 | `decode_composite_store` L3655 | adopts the seam pass, or keeps the registry pass when the slivers do not make it manifold | R\* |
| 13 | `_apply_unordered_dedup` L2156 (L2177, L2204) | `apply_unordered_dedup` L3005 (L3014, L3060) | the deduplicated list, only when it is manifold | R |
| 14 | `decode_composite_store` relist adoption L2891-L2925 | L3715-L3729 | the relist-skip candidate, only when manifold, boundary not grown, vertices covered, degenerate-free | R |
| 15 | `decode_composite_store` multi-region second chance L2959-L2978 | L3780-L3788 | the multi-region merge, only when manifold and degenerate-free | R |
| 16 | `decode_composite_store` pool-less fallback L2807-L2817 | L3621-L3627 | the multi-region merge for a store whose single-rep walk raised | R |
| 17 | `_decode_multiregion` L2322 (merge L2512, weld merge L2553; `_adoptable` L2610) | `mr_emit_reps` L3335 (L3420, L3468); `mr_adoptable` L3572 | per-period reps at their offsets | D, then R |
| 18 | `grid._admit` L573 (`_triangulate` L461 appends L476-L477; check L597) and `_relaxed_triangles` L487 (L534-L535; checks L645, L652) | `admit` L643 (L580-L581, check L663); `relaxed_triangles` L678 (L719-L720, checks L787-L788) | one structured point grid | R |
| 19 | `grid.scan_part` L602 (L662, L674) | `scan_part` L736 (L797, L816) | admitted grids at their offsets | D |
| 20 | `composite.decode_record_sets` L3719 (`_triangulate` L3813 with `seam_area=None`, weld append L3824) | no twin | each record set of the opt-in pilot (`export_record_set_components`); every refused primary loop takes the keep arm and nothing re-checks the set | **N** |
| 21 | `surface.tessellate` L1100 (L1189, L1193; check L1198) | `tessellate` L1261 (L1359, L1364; check L1373) | one B-spline patch grid | R |
| 22 | `surface.scan_part` L1241 (L1296, L1333) | `scan_part` L1389 (L1437, L1495) | tessellated a5 and E5 patches at their offsets | D |
| 23 | `face_gp._decode_counter_table` L368 (appends L426-L441), `_decode_face_gp` L458 (L531-L541), into `SubRecord.triangles` | `decode_counter_table` L357 (L420-L436), `decode_face_gp` L464 (L566-L578) | one sub-record's triangles (not yet exported) | G via row 24 |
| 24 | `face_gp._gate_sub_record` L557 (admit L582) and `_assemble` L593 (dedup, admit L627, append L631) | `gate_sub_record` L603 (L632), `assemble` L640 (L657, L666) | gated sub-records of one span | G |
| 25 | `face_gp.scan_part` L642 (L717) | `scan_part` L686 (L749) | assembled spans at their offsets | D |
| 26 | `seebody_gp._scan` L411 (record admit L604, node append L605) | `scan_part` L405 (L754, L756) | one exactly closed record per node | G |
| 27 | `seebody_gp._scan` node merge L620, check L624 | L764, check L773 | nodes at their offsets; the whole scan is refused when not manifold | D, then R |
| 28 | `e5_planar.decode` L119 (inner appends in `_triangulate_cylinder_face` L2278, `_ear_clip_once` L2880, `_orient_shell` L2940; check L288-L289) | no twin (`torus.rs` ports two helpers, not wired) | one E5 planar body, refused unless closed, manifold and oriented | R |

Not export sites (they build other lists): `curves.py` L277 (dup-pin battery
pairs), `dup_pin_oracle.py`, `export._build_face_groups` (groups an already
exported list), `display.py` (emits no triangle), and the `src/catpart/brep/shell.py` /
`src/catpart/brep/graph.py` one-record calls of `facets.decode_soup` (B-rep partition,
not the mesh export).

## The "neither" rows

Two rows are N. Both are the only places where triangles reach an exported
list without an `admit` and without any `mesh_stats` look:

* **Row 1, `facets._decode_soup` (Python and Rust).** The clean-store route
  (`export._export_store`) exports the soup as decoded. A relisted record or
  a relisted loop over-uses its edges and the export reports `not-manifold`.
  The composite route has the stage-15 dedup and the relist pass for the
  same writer habit; the clean route has neither.
* **Row 20, `composite.decode_record_sets` (Python only, opt-in pilot).**
  It calls `_triangulate` with `seam_area=None` and `relist_skip=False`, so
  every loop the guard refuses is kept and folded (row 3), and the set gets
  none of the store-level re-checks (rows 12-16). The pilot is not on the L2
  route; `export._export_record_sets` only reports a combined manifold flag.

The primary keep arm (row 3) is R\* on the L2 route, not N: the guard is
consulted and the store-level second chances re-check the list, but a
store none of them resolves is exported not-manifold on purpose (never drop
real surface, `PRIMARY_LOOP_AREA_REL`). N-610 (#902, #1047) pins both arms;
no new sub-issue is proposed for it.

## Measurement on the N-612 fuzz (synthetic, not Dev)

The N-612 fuzz (`tests/test_fixture_fuzz.py`, cases 0-9,999) was re-run at
`c4509406` and each not-manifold export attributed to its site. 7,827 cases
export; **1,187 are not manifold and 0 of them pass L2** (the end-of-route
report works). PR #1048 reported 1,037 for the same budget on its own base;
at `c4509406` the seed list also draws the two N-610 fixtures
(`primary-keep-fin`, `primary-keep-relist`; 181 of the 1,187 come from
them), so the two counts are not comparable case for case.

| Site | Cases | With the `relist` operator |
|---|---:|---:|
| row 1, clean-store `_decode_soup` | 635 | 635 |
| row 3 keep arm, `identity-table-walk` | 517 | 248 |
| row 3 keep arm, `identity-per-rep` | 30 | 20 |
| row 3 keep arm, `identity-mixedwrite-reps` | 5 | 5 |

Every composite not-manifold case carries `primary_loop_kept`; no other
composite site produced one. On the 635 clean-store cases, the stage-15
dedup law applied to the exported soup (`_apply_unordered_dedup` with the
written points, one index space) resolves 517, declines 33, and finds no
coordinate duplicate in 85. That is a lead for the row-1 sub-issue, not a
metric: fuzz cases are synthetic and L2 moves only through a fitness row.

Reproduce (local, about 50 s):

```
PYTHONPATH=src:.:tests python - <<'EOF'
from collections import Counter
from test_fixture_fuzz import fuzz_case
from catpart.geometry.export import _export_data
from catpart.geometry.errors import ExportError
from catpart.geometry.mesh import mesh_stats
c = Counter()
for i in range(10000):
    _v, applied, data = fuzz_case(i)
    try:
        s, _p, tri = _export_data(data)
    except ExportError:
        continue
    if mesh_stats(tri).manifold:
        continue
    comp = s.get("composite")
    site = ("row 1" if comp is None else
            "row 3 " + comp["stage"] if comp.get("primary_loop_kept") else
            "other " + comp["stage"])
    c[(site, "relist" in applied)] += 1
print(c)
EOF
```

## Sub-issue drafts (one per N row)

Not filed by this PR (the agent does not open issues); the chief of staff or
the owner files them as children of #79 with the Lever form.

**Draft A: clean-store soup has no edge guard or dedup (row 1).**
`facets._decode_soup` / `facets::decode_soup` export every decoded triangle.
Do: on Dev, count the clean-store L2 `not-manifold` rows whose soup carries
coordinate-duplicate triangles; try the stage-15 law at the clean-store
export site (fire only on a not-manifold soup, adopt only a manifold
result, else keep the soup verbatim), Python and Rust together with green
parity. Done when: an A/B CSV and a no-regret fitness row (ADR-0001), or a
committed negative result (ADR-0008). Lead: 517 of 635 fuzz cases resolve.

**Draft B: record-set pilot keeps every refused loop (row 20).**
`decode_record_sets` runs `_triangulate` with the seam off and no
store-level re-check. Do: decide whether the pilot should run the same
seam/dedup/relist gates per set or refuse a not-manifold set; the pilot is
opt-in and has no Rust twin, so this is an owner decision before any code.
Done when: the decision is recorded, and if code changes, a test pins it.

## What this does not show

* It is a static reading plus one synthetic run. No Dev or held-out part was
  decoded; no L1/L2/L3 or exact-STEP figure is claimed.
* The Rust column is read, not executed against the fuzz. The Rust rows
  mirror the Python ones line for line except rows 20 and 28 (no twin).
* "D" relies on index-disjoint offsets; it says nothing about two units that
  share coordinates (the dedup's job, row 13).
