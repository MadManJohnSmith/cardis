---
sources:
  - docs/evidence/data/n84-full-dev-roundtrip.csv
---
# #84: the byte-identical rewrite on the whole Dev split

## Question

After #1669 and #1781, on how many Dev files does `catpart-rewrite` emit the
input bytes, over the whole Dev split and not only the files that still exist
at their current upstream address?

## Result

On `main` `79e6d03b`, every Dev file with a CATIA header magic is rewritten
byte-identical (sha256 equal): **1,745 of 1,745**. No file is refused, none
differs, and all 1,745 are still covered with the resync walk off. The 6 other
Dev rows of the manifest were not present (the writer does not apply to them).

69 files had moved upstream. Each was taken from an older commit of its source
repository and accepted only when its sha256 matched the manifest.

## Reproduce

```
python3 -I scripts/triage/n520_rewrite_roundtrip.py --corpus-root <dir with corpus/> --out docs/evidence/data/n84-full-dev-roundtrip.csv
```

Dev rows only (ADR-0005).

## What this does NOT show

- No Held-out number. The acceptance of #84 asks for it under the fitness
  protocol (ADR-0001), and this is not a fitness row.
- That CATIA opens a rewritten file.
- That any byte the writer carries unchanged is understood.
