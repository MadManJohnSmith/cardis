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

test("declined records and dup-pin welds are both named", () => {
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
  assert.equal(badges[0].text, "Partial mesh · 73 records skipped");
  assert.match(badges[0].code, /primary-loop-manifold-skip/);
  assert.equal(badges[0].title, "Some geometry records in this file could not be exported");
  assert.equal(badges[1].text, "Inferred welds · 58,205 loops");
  assert.equal(badges[1].code, "curve-entry-loops-exported-dup-pin");
});

test("inferred grids and untrimmed surfaces are labelled", () => {
  const badges = qualityBadges({ status: "inferred", declined: {}, declined_total: 0, dup_pin_loops: 0, inferred_grid_meshes: 2, untrimmed_bspline_surfaces: 4 });
  assert.deepEqual(badges.map((b) => b.text), [
    "Inferred grid mesh · 2 grids",
    "Untrimmed B-spline surfaces · 4",
  ]);
});

test("dup-pin welds alone (nothing declined) still show a badge", () => {
  const badges = qualityBadges({ status: "inferred", declined: {}, declined_total: 0, dup_pin_loops: 2, inferred_grid_meshes: 0, untrimmed_bspline_surfaces: 0 });
  assert.deepEqual(badges.map((b) => [b.kind, b.text]), [["inferred", "Inferred welds · 2 loops"]]);
});
