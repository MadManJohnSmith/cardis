# dyn-823: the reported L2 coverage field, and whether it sees the T3 gain (2026-12-14)

Issue #914 (N-642), parent #78 (#50/#61). The field is reported and never
gated (ADR-0001). The numbers below come from a local measurement on Dev rows
only. They are not a fitness row: fitness rows come only from the owner's run
(ADR-0003).

## Question

L2 counts pass/fail files. The T3 relaxed families (#61) added +22,578
triangles and +176,185.3 mm² to 115 parts that already passed, with 0
manifold regressions, and the L2 rate did not move
([2026-11-25 landing audit](2026-11-25-relaxed-facets-landing.md)). #78 asks
for a reported field that makes such a gain visible to review without
changing any gate:

1. choose the metric, its denominator and its blind spot;
2. report it in the L2 report, not as a gate;
3. re-measure and check that the T3 gain shows while pass/fail stays put;
4. pin the field and its non-gating with a test.

## 1. The metric

The field starts from the reference-free proxy of
[`measure_viewer_fidelity.py`](../../scripts/triage/measure_viewer_fidelity.py)
(the 2026-11-18 viewer audit). The other two candidates of #78 need a
reference: `benchmark_ground_truth.py`'s `area_ratio`/Chamfer/Hausdorff need a
STL/OBJ per part, and the T3 base-vs-shipped delta needs a second export.
Neither exists in a single fitness run.

Per exported part, from the PLY the engine wrote
([`catpart.fitness.coverage`](../../src/catpart/fitness/coverage.py)):

| key | definition |
| --- | --- |
| `area_mm2` | summed Euclidean area of the emitted triangles |
| `bbox_diag_mm` | diagonal of the decoded pool's envelope (the extents the L2 bounding-box check reads) |
| `area_density` | `area_mm2 / bbox_diag_mm²`; null for a zero envelope |
| `used_vertex_fraction` | pool vertices that a triangle references / pool vertices |

Per split, over the L2-pass parts: `parts`, `unmeasured` (pass parts whose
PLY could not be read), `area_mm2_sum`, **`area_density_sum`** (the field's
headline), `area_density_median` and `used_vertex_fraction_median`.

Why this denominator and this sum. The denominator is each part's own
envelope, so a 5 mm washer and a 2 m plate weigh the same and the sum is not
a raw-area total that one big part dominates. Area, not triangle count, is
the numerator, so mesh density does not count as surface: the PCB `0x41`
slivers (+2,084 triangles for +0.108 mm²) barely move it. The sum, not a mean
or median, is the headline: a gain on one part raises the sum by that gain,
whereas a median says nothing about the size of a gain away from the middle part.

Blind spots:

- **No ground truth.** The envelope is not the true surface. A low density
  is not a decode bug (sheets, wireframes and thin parts score low), and the
  field never claims fidelity.
- **Population and surface mix in the sum.** A part that newly passes adds
  its whole density. Compare two runs part by part with
  `catpart.fitness.coverage.paired_delta` (parts that pass in both, paired by
  SHA-256) whenever the pass sets differ.
- **Overlap counts twice.** A duplicated or overlapping triangle adds area
  without adding surface.
- **The envelope can move.** A new vertex outside the old pool extents grows
  the denominator, so a part can gain area and lose density. T3 adds no pool
  vertices: the envelope is unchanged on all 110 carriers below.
- **Rounding.** Densities are kept to 6 decimals, so a gain below about
  `5e-7 × bbox_diag²` does not show (3 of the 110 carriers below).

Naming: #78 says "fidelity field". In this repository *Fidelity* means
Python ≡ port decode identity (GLOSSARY), so the report key is `coverage`,
the word the triage script already uses for these proxies.

## 2. Where it is reported

[`run_fitness`](../../src/catpart/fitness/runner.py) attaches `l2.coverage`
to every exported part (`null` when the export failed or its PLY cannot be
read) and `splits.<split>.l2.coverage` to each split block. It is computed
after the L2 gate has scored the export, from the PLY that both engines
(`python`, `rust`/`fast`) write. The export summary and `src/catpart/geometry/`
are untouched, so there is no port twin. Nothing in `scalars`, `accepted`,
`no_regret` or the history row reads or carries it. The report schema
documents both shapes additively.

## 3. Does it see the T3 gain?

Method:
[`scripts/triage/coverage_field_t3.py`](../../scripts/triage/coverage_field_t3.py)
takes the 115 T3 carriers of
[`relaxed-facets-delta.csv`](data/relaxed-facets-delta.csv), keeps the
manifest rows with `split == dev` (110; the other 5 are held-out and were not
opened), and measures each part twice through the runner's own per-part
seam, `_measure_l2` then `_l2_coverage`:

- `base`: T3 off (`composite.RELAXED_SHORT_MARKERS = ()`, the same patch as
  `measure_relaxed_delta.py`);
- `shipped`: the markers as shipped at `origin/main` 6252900.

```sh
python scripts/triage/coverage_field_t3.py --corpus-root /path/to/corpus/root   # ~3 min
python scripts/triage/coverage_field_t3.py --check                               # corpus-free
```

Data: [per-part CSV](data/dyn-823-coverage-field-t3.csv) (110 rows) and
[claims](data/dyn-823-coverage-field-t3-claims.csv). `--check` re-derives
every claim from the per-part CSV.

| | base (T3 off) | shipped | change |
| --- | ---: | ---: | ---: |
| L2 pass | 110 / 110 | 110 / 110 | 0 verdict changes |
| `area_density_sum` | 152.256150 | 154.205065 | **+1.948915 (+1.28%)** |
| `area_mm2_sum` | 10,521,175.25 | 10,696,162.67 | +174,987.42 (+1.66%) |
| `area_density_median` | 1.189212 | 1.217055 | +0.027843 |

Paired by part: 110 paired, **107 gained density, 0 lost**, 3 unchanged. The
3 unchanged parts gained +0.000265, +0.000008 and +0.265 mm²: below the
6-decimal density rounding of their envelopes (`SP02_ALPHA_Cage_Para`,
`ECROU (1)`, `TouchRows_Solders`). The paired area delta, +174,987.42 mm²,
equals the sum of the committed 2026-11-25 per-file delta over the same 110
Dev rows (174,987.42 mm²). The field reproduces the audit's number through the
fitness seam.

The largest density gains are `SP02_BETA_COIFFE` (+0.409), `PartWithPlane…`
(+0.318), `CAATestModifyJoggle` (+0.240), `Disc-2DL` (+0.142) and
`Support-plate` (+0.120). `Support-plate` has the largest area gain
(+51,694 mm²) but a large envelope, which is the normalisation at work.

Reading: on the T3 carriers the field rises while all 110 L2 verdicts stay
the same. In a full fitness report the same +1.95 lands in
`splits.dev.l2.coverage.area_density_sum`. The split's total will be larger,
because it sums over every Dev pass part, and `paired_delta` against the
previous report isolates the +1.95.

What this does not show: a real fitness row with the field. A run needs both
splits, held-out included, so it is the owner's run (ADR-0001, ADR-0003). The
first accepted row with the field becomes the field's baseline. Earlier
reports have no `coverage` keys, and `paired_delta` then pairs nothing.

## 4. Pins

[`tests/test_fitness_coverage.py`](../../tests/test_fitness_coverage.py):
closed forms (a 3-4 triangle with an unused vertex, the golden 20×100×60
box), the exporter-only PLY reader, agreement with `measure_viewer_fidelity`
on the box, the split aggregate (pass parts only), `paired_delta` ignoring a
newly passing part, the field through the real export seam, and non-gating.
Against the same baseline, second runs whose coverage rises, falls or
cannot be measured get the same `scalars`, `accepted` and `no_regret`, and
the history row never carries the field.
