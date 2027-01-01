---
sources:
  - docs/evidence/data/typed-parameter-values-parts.csv
  - docs/evidence/data/typed-parameter-values-types.csv
  - docs/evidence/data/typed-parameter-values-summary.csv
---
# Typed parameter values: integers, truth values, strings and formulas (2027-01-01)

Issue #83, specification-tree half.

## Question

`scan_spec_tree` reads only float64 values that sit beside an inline name. Can integer,
boolean and string parameters, and the text of formulas, be located and decoded in Dev
parts?

## Answer

Yes, in the framed object streams that 1,046 of the 1,315 measured parts carry. The
stream is a closed grammar: every length field, attribute record and literal ends exactly
where the next one starts. dyn-44 left the binding of names to values undecided because
it searched with a fixed offset into the name table. The binding is a reference into the
string pool of the same stream, and it has two encodings with different bases.

## Method and reproduce

`catpart.parametric.typed_values` walks a stream by its own lengths and searches for
nothing inside it. An object whose records do not close is counted and gives no value.

```sh
python scripts/triage/typed_parameter_census.py --measure --corpus-root <root>
python scripts/triage/typed_parameter_census.py --check
```

Scope: Dev parts of `manifests/corpus-manifest.csv` only. 66 [derived: 1,381 - 1,315] of
them were not on the disk of this run.

## Result

| Measure | Count | Parts |
| :--- | ---: | ---: |
| Framed streams walked to their end | 3,387 | 1,046 |
| Streams skipped (chunk chain does not close) | 1 | 1 |
| Objects | 553,278 | 1,046 |
| Objects not parsed | 27 | 24 |
| Literal objects, all parsed | 90,292 | 1,045 |
| ... magnitudes (`LENGTH`, `ANGLE`, `MASS`, ...) | 43,471 | 1,045 |
| ... enumerations (with `Boolean`) | 32,967 | 588 |
| ... reals without magnitude | 9,574 | 510 |
| ... strings | 2,368 | 323 |
| ... integers | 1,912 | 259 |
| ... marked as set | 50,564 | 759 |
| Truth-value attributes | 103,051 | 1,045 |
| Relations (expression and signature) | 4,763 | 193 |
| Set `LENGTH`/`ANGLE` literals where the old reader finds no design parameter | 28,127 | 742 |

### Checks that do not use the walk

* **References.** Attribute ids under 5,120 [derived: 0x1400] are shared by all files. The
  one-byte reference `b` means pool item `b - 0x34` (zero-based), and `32 <u32 n>` means
  item `n - 1`. Against the most frequent name of each id, the one-byte form agrees on
  1,076,007 references and disagrees on 8,397. Shifted by one item it agrees on 369 or
  1,603. The u32 form, which did not build the table, agrees on 186,731 and disagrees on
  5,779; shifted, on 218 or 893.
* **Type names.** Each literal stores a type name and a type code. Every magnitude
  literal has the name of a physical magnitude, every named real is `Real`, every named
  integer `Integer` and every named string `String`
  (`typed-parameter-values-types.csv`).
* **Mass properties against the mesh.** The stored `VOLUME` (m3) is within 2 % of the
  volume of the exported mesh (dyn-21 CSV) on 17 of 40 parts, and the stored `AREA` (m2) on
  20 of 42. Compared with the mesh of the next part in the list, 0 of 40 and 0 of 42. The
  rest disagree; why is not known. A property saved before the last edit would do it.
* **Mass against volume.** 34 parts store one of each. On 24 of them the ratio is the
  density of water in SI units (`mass_is_1000_volume`).
* **One-byte reals.** `e7`, `e8` and `e9` are 1, 0 and -1. With them, the first six numbers
  of a nine-number `DataBloc` are two unit vectors at right angles on 3,738 of 3,752.
* **Formulas.** Every `#n_` used in an expression is declared in its signature, on 4,763 of
  4,763 relations.

### Labels

| Claim | Label |
| :--- | :--- |
| String pool references, both bases | established |
| Reals, magnitudes, integers and strings of literals and attributes | established |
| Truth-value attributes (type code `08`): only 0, 1 or absent occur | established |
| Relation text (`body`) and signature (`param`) | established |
| `LENGTH` in mm, `ANGLE` in degrees, `VOLUME` and `AREA` in SI units | candidate |
| `is_set` flag: the value is the user's, not a default | candidate |
| `Boolean` literals: which of 1 and 2 is true | open |
| Names of the other enumeration values | open |
| The feature that owns a literal | open |
| The flags byte of a literal and of an object header | open |

## Limits

* The literal is named by its role (`Depth`, `Offset`), not by its feature. An object
  table after the objects seems to hold the owner; it is not decoded, so two pads in one
  part give two values `Length` and nothing says which is which.
* `Boolean` literals come out as an enumeration with the stored number. 0 is mostly found
  on unset literals. No part shows which of 1 and 2 means true.
* 269 parts have no framed stream. They use the older inline layout with the same type
  codes: of the plain records beside a name, 5,418 of 5,558 integers and 323 of 323 truth
  values end at the next marker. Their strings are references into a table that is built
  along the stream, which this reader does not do. Nothing is decoded there yet.
* No revision pair was used. Issue #83 asks for changed parameters, and N-504 answers that
  for the inline reals only.
* The mesh comparison uses dyn-21 measures of an earlier exporter.

## Earlier notes this changes

* dyn-44 N-05 (`name = table[id - 0x35]` not discriminable): decided. The base is `0x34`
  into the pool of the stream that holds the record.
* dyn-14 V-06 (no unit beside a value) stands for the inline records. A framed literal
  stores the name of its magnitude.

## 2027-01-01: owners decided

The feature that owns a literal, open above, is decided in
[the owners note](2027-01-01-typed-value-owners.md): it comes from the link records.
