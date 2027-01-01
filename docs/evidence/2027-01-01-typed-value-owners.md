---
sources:
  - docs/evidence/data/typed-value-owners-parts.csv
  - docs/evidence/data/typed-value-owners-paths.csv
  - docs/evidence/data/typed-value-owners-summary.csv
---
# The feature that owns a typed value (2027-01-01)

Issue #83, specification-tree half. Continues
[the typed values note](2027-01-01-typed-parameter-values.md), which left the owner open.

## Question

The framed streams give values such as `Length = 15`. Which pad, hole or sketch does each
one belong to?

## Answer

The stream says so. After its objects it stores one link record per object, in the same
order, and the record holds the id of the object that owns it. Followed upwards, the
links give `Length = 25` the chain `Limit.1`, `Pad.1`, `MechanicalTool.1`, `Part1`. Of
90,292 literals, 89,999 get at least one owner, 265 are at the top of their stream and 28
do not resolve.

## The law

* Chunk `08` is a run of `09` records. Record *n* belongs to object *n*. This holds in all
  3,387 streams: the run closes exactly and the counts are equal.
* Each object header stores the object's own id (`ea <u32>`). Ids skip deleted objects, so
  an id is not a position. Reading it as a position is right only until the first gap.
* A record opens with presence bits, then the fields they announce, in a fixed order:
  class, a link, a number, **the owner id**, a second id. An inner `0a` chunk with the
  object's other links follows and ends the record.
* The header of some types also stores an instance number. With the name it gives
  `Sketch.2`. A renamed object keeps both and adds the attribute `MMAlias`.

The byte layout is in [`parametric-records.md`](../format/parametric-records.md) section 7.

## Method and reproduce

```sh
python scripts/triage/typed_value_owner_census.py --measure --corpus-root <root>
python scripts/triage/typed_value_owner_census.py --check
```

Scope: the 1,315 Dev parts of `manifests/corpus-manifest.csv` on the disk of this run; 66
more were not on it. 1,046 of the parts have a framed stream.

## Result

The decoder uses none of these checks.

| Check | Holds | Control |
| :--- | ---: | ---: |
| The owner id is an object of the stream | 540,858 of 540,914 | |
| The owner lists the child among its own links (the `0a` chunk of another record) | 540,708 of 540,715 | 56,705 of 540,688 for the object with the next id |
| ... with the owner taken from the next record instead | | 288,534 of 536,184 |
| The class number in the record goes with one stored type in its stream | 526,388 of 526,388 | 390,827 of 524,053 when records are shifted by one |
| Name and number repeat under one owner | 533 of 437,686 | 214,267 repeat within one stream |
| A `Radius` constraint equals the radius of a circle in its own sketch | 1,923 of 2,040 | 478 of 2,040 in the next sketch |
| A path in a relation text leads to exactly one value | 10 of 10 | |

* **Shifted controls.** Brothers often stand next to each other, so the next record often
  has the same owner or type. That is why those two controls are far from zero.
* **Radius.** This one compares stored numbers, not links. The table uses the parts with two
  sketches or more, where a control exists; over all parts it is 2,414 of 2,554.
  The remaining constraints were not examined.
* **Paths.** CATIA wrote texts such as `` `PartBody\D 6.5\HoleLimit.9\Depth` `` into some
  relations. The ten come from six files and are only five different paths
  (`typed-value-owners-paths.csv`). Each picks one literal among 2 to 55 of the same name.
  Two rules were needed: a constraint is shown with the name of its value (`Length.22`), and
  a path written before a rename uses the old name and number. The second rule was added
  after four paths failed with the alias alone. The body name (`PartBody`) is not checked.

### Labels

| Claim | Label |
| :--- | :--- |
| One link record per object, in the order of the objects | established |
| The owner id and the chain it gives | established |
| The instance number and `MMAlias` as parts of the displayed name | established for the objects on the paths, candidate for other types |
| The class number | established where the type text is stored; used for the check only |
| The second id of a record | open |
| The link that can stand beside the class | open |
| Which attribute of the owner points at the value (`StartLimit`, `EndLimit`) | readable in the `0a` chunk, not emitted |

## What the reader gives

`scan_typed_values(data, owners=True)` fills `TypedValue.owners`: a tuple of `ValueOwner`,
nearest first, each with `label`, `name`, `number`, `alias`, `type_name` and `offset`. For
an attribute the first one is the object that carries it. Without the option the output is
as before and `owners` is `None`.

* An empty tuple means that the record names no owner in this stream.
* `None` means unresolved: the id is missing or used twice, the links make a cycle, a record
  does not close, or the chain is longer than 64 objects. The longest measured is 13.
* A stream whose records do not match its objects gives no owner at all.

## Limits

* The chain is the one the file stores. Above `Pad.1` comes a body type such as
  `HybridBody.1` or `MechanicalTool.1`; the user sees `PartBody`, and that name is stored
  only when the body has an alias.
* A sketch used by one pad is owned by that pad, so its dimensions have both in the chain.
* An owner in another stream or file ends the chain there.
* `type_name` is `None` in the oldest layouts (stream versions 27 to 30), which store no
  type text. The class check leaves them out.
* The 269 parts without a framed stream are untouched.
