# ADR-0005: Split hygiene and held-out policy

The corpus is split into Dev and Held-out by repo/author, never by file, because
near-duplicate parts and repeated standard components would leak across a
per-file split (ADR-0001). The exact-STEP work adds many repeated full-corpus
runs, so the same boundary is applied per run: design, fitting and debugging
open only `split == "dev"` plus the TR-1700 CATIA oracle; held-out v1 is
reserved for the final wave run; held-out v2 is never opened, and the corpus
runner refuses its paths structurally rather than relying on an instruction.
This is the split-hygiene rule of the coding plan
([§1](../agents/archive/exact-step-coding-plan-2026-12-06.md)).

Evidence: every exact-STEP evidence note states its scope and was measured on
dev (or dev + TR-1700) only — the wave-5 full-dev run
([2026-12-07](../evidence/2026-12-07-exact-step-wave5-dev-run.md), PR #136), the
corner-refit diagnosis ([dyn-18 note](../evidence/2026-12-07-corner-refit-root-cause.md),
PR #121), the unfitted-face taxonomy (PR #130), the no-closed-shell diagnosis
(PR #131), the empty-mesh and mesh-gap notes (PR #133, #135). The revision
harvest applies the same rule to its repo selection
([git-revisions note](../evidence/2026-12-06-git-revisions.md), PR #116): only
repos whose every manifest row is dev, and which are not held-out, qualify.

## Considered Options

- Measure on every split continuously: rejected — it turns the reported rate
  into an overfit number and leaves no honest verification set.
- Keep the boundary by instruction only: rejected — an instruction is not a
  guard; the runner enforces it in code.
- Split per file instead of per repo/author: rejected in ADR-0001 for leakage.

## Consequences

- The dev (and TR-1700) number is the design signal; held-out v1 is quoted only
  in the final run, and no intermediate claim covers it.
- A ticket that needs a held-out read is a STOP, not a local decision.
- Every note carries its scope statement, and a figure measured on another
  split or tree is labelled as such.
