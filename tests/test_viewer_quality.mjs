// The viewer's loss/inference badges (honesty audit 2026-11-29): a passing
// export with declined records, dup-pin welds, inferred grids or untrimmed
// B-spline surfaces must show a visible label; a complete one shows none.
import test from "node:test";
import assert from "node:assert/strict";
import { qualityBadges } from "../site/viewer/gate.js";

test("a complete export shows no badge", () => {
  assert.deepEqual(qualityBadges({ status: "complete", declined: {}, declined_total: 0, dup_pin_loops: 0, inferred_grid_meshes: 0, untrimmed_bspline_surfaces: 0 }), []);
  assert.deepEqual(qualityBadges(null), []);
});

test("declined records and estimated seams are both named in plain language", () => {
  const badges = qualityBadges({
    status: "partial+inferred",
    declined: { "primary-loop-manifold-skip": 71, "route-records-refused": 2 },
    declined_total: 73,
    dup_pin_loops: 58205,
    inferred_grid_meshes: 0,
    untrimmed_bspline_surfaces: 0,
  });
  assert.equal(badges.length, 2);
  assert.equal(badges[0].kind, "partial");
  assert.equal(badges[0].text, "Partial mesh · 73 skipped");
  assert.ok(!badges[0].title.includes("primary-loop-manifold-skip"));
  assert.match(badges[0].code, /primary-loop-manifold-skip/);
  assert.equal(badges[1].text, "Estimated seams · 58,205 loops");
  assert.ok(!badges[1].text.includes("dup-pin"));
  assert.ok(!badges[1].title.includes("dup-pin"));
  assert.equal(badges[1].code, "curve-entry-loops-exported-dup-pin");
});

test("estimated surface grids and untrimmed curved surfaces are labelled", () => {
  const badges = qualityBadges({ status: "inferred", declined: {}, declined_total: 0, dup_pin_loops: 0, inferred_grid_meshes: 2, untrimmed_bspline_surfaces: 4 });
  assert.deepEqual(badges.map((b) => b.text), [
    "Estimated surface grids · 2 grids",
    "Untrimmed curved surfaces · 4",
  ]);
  for (const b of badges) {
    assert.ok(!/[a-z]+-[a-z]+-[a-z]+/.test(b.title), `tooltip must not expose hyphenated internal codes: ${b.title}`);
  }
});

test("estimated seams alone (nothing skipped) still show a badge", () => {
  const badges = qualityBadges({ status: "inferred", declined: {}, declined_total: 0, dup_pin_loops: 2, inferred_grid_meshes: 0, untrimmed_bspline_surfaces: 0 });
  assert.deepEqual(badges.map((b) => [b.kind, b.text]), [["inferred", "Estimated seams · 2 loops"]]);
});
