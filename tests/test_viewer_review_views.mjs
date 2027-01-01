import test from "node:test";
import assert from "node:assert/strict";

import {
  REVIEW_SCHEMA_NAME,
  REVIEW_SCHEMA_VERSION,
  createReviewState,
  resetReviewState,
  captureSectionSnapshot,
  applySectionSnapshot,
  createSavedView,
  renameSavedView,
  updateSavedView,
  moveSavedView,
  deleteSavedView,
  createCallout,
  updateCalloutText,
  toggleCalloutVisibility,
  deleteCallout,
  isPointClipped,
  projectWorldPoint,
  computeCalloutLayout,
  drawCalloutsToCanvas2D,
  serializeReviewJson,
  parseReviewJson,
  applyImportedReview,
} from "../site/viewer/review_views.js";

import { createSectionState, buildClippingPlanes } from "../site/viewer/section.js";

const SAMPLE_POSE = {
  az: 0.785,
  pol: 0.955,
  radius: 120,
  target: [10, 20, 30],
  up: [0, 1, 0],
};

test("saved views: create, rename, update, reorder, and delete", () => {
  const state = createReviewState();
  const sec = createSectionState();
  sec.open = true;
  sec.axes.x.slider = 640;
  sec.axes.y.enabled = true;
  sec.axes.y.flipped = true;
  sec.axes.y.slider = 320;

  const v1 = createSavedView(state, {
    name: "  Boss clearance  ",
    pose: SAMPLE_POSE,
    projection: "orthographic",
    section: captureSectionSnapshot(sec),
    explodedScale: 0.75,
  });
  assert.ok(v1);
  assert.equal(v1.name, "Boss clearance");
  assert.equal(v1.projection, "orthographic");
  assert.equal(v1.explodedScale, 0.75);
  assert.equal(v1.section.open, true);
  assert.equal(v1.section.axes.x.slider, 640);
  assert.equal(v1.section.axes.y.enabled, true);
  assert.equal(v1.section.axes.y.flipped, true);

  const v2 = createSavedView(state, {
    name: "",
    pose: { ...SAMPLE_POSE, az: 1.5 },
    projection: "perspective",
    section: captureSectionSnapshot(createSectionState()),
    explodedScale: 0,
  });
  assert.ok(v2);
  assert.equal(v2.name, "View 2");
  assert.equal(state.views.length, 2);

  // Rename
  assert.ok(renameSavedView(state, v2.id, "Side cut"));
  assert.equal(v2.name, "Side cut");
  assert.equal(renameSavedView(state, v2.id, "   "), null);

  // Reorder
  assert.equal(moveSavedView(state, v1.id, -1), false);
  assert.equal(moveSavedView(state, v2.id, -1), true);
  assert.deepEqual(state.views.map((v) => v.id), [v2.id, v1.id]);
  assert.equal(moveSavedView(state, v2.id, 1), true);
  assert.deepEqual(state.views.map((v) => v.id), [v1.id, v2.id]);

  // Update pose/section/explode
  const updated = updateSavedView(state, v1.id, {
    pose: { ...SAMPLE_POSE, radius: 55 },
    projection: "perspective",
    section: captureSectionSnapshot(createSectionState()),
    explodedScale: 1.5,
  });
  assert.equal(updated.pose.radius, 55);
  assert.equal(updated.projection, "perspective");
  assert.equal(updated.section.open, false);
  assert.equal(updated.explodedScale, 1.5);

  // Apply section snapshot back to mutable sectionState
  const targetSec = createSectionState();
  applySectionSnapshot(targetSec, sec);
  assert.equal(targetSec.open, true);
  assert.equal(targetSec.axes.x.slider, 640);
  assert.equal(targetSec.axes.y.enabled, true);
  assert.equal(targetSec.axes.y.flipped, true);

  // Delete
  assert.equal(deleteSavedView(state, v1.id), true);
  assert.equal(state.views.length, 1);
  assert.equal(deleteSavedView(state, "missing"), false);
});

test("3D callouts: create, sanitize text, edit, toggle visibility, delete, reset", () => {
  const state = createReviewState();
  const c1 = createCallout(state, {
    position: [12.5, -4, 8],
    normal: [0, 2, 0],
    text: "Check fillet radius\n<script>alert(1)</script>",
  });
  assert.ok(c1);
  assert.deepEqual(c1.position, [12.5, -4, 8]);
  assert.deepEqual(c1.normal, [0, 1, 0]);
  // Plain text preserved (rendered with textContent/fillText), newlines collapsed
  assert.equal(c1.text, "Check fillet radius <script>alert(1)</script>");
  assert.equal(c1.visible, true);

  // Invalid position rejected
  assert.equal(createCallout(state, { position: [NaN, 0, 0], text: "bad" }), null);

  assert.ok(updateCalloutText(state, c1.id, "Fillet R3.0 interference"));
  assert.equal(c1.text, "Fillet R3.0 interference");

  toggleCalloutVisibility(state, c1.id);
  assert.equal(c1.visible, false);
  toggleCalloutVisibility(state, c1.id, true);
  assert.equal(c1.visible, true);

  assert.equal(deleteCallout(state, c1.id), true);
  assert.equal(state.callouts.length, 0);

  createCallout(state, { position: [1, 2, 3], text: "Temp" });
  resetReviewState(state);
  assert.equal(state.callouts.length, 0);
  assert.equal(state.views.length, 0);
});

test("isPointClipped respects single and multi-axis section clipping planes", () => {
  const sec = createSectionState();
  const fit = { center: { x: 0, y: 0, z: 0 }, radius: 100 };

  // Closed section -> no clipping planes
  assert.equal(isPointClipped([50, 0, 0], buildClippingPlanes(sec, fit)), false);

  // Open X at midpoint (offset = 0, unflipped -> keeps x <= 0)
  sec.open = true;
  const planesX = buildClippingPlanes(sec, fit);
  assert.equal(isPointClipped([-10, 0, 0], planesX), false);
  assert.equal(isPointClipped([0, 0, 0], planesX), false);
  assert.equal(isPointClipped([10, 0, 0], planesX), true);

  // Flipped X -> keeps x >= 0
  sec.axes.x.flipped = true;
  const planesXFlipped = buildClippingPlanes(sec, fit);
  assert.equal(isPointClipped([10, 0, 0], planesXFlipped), false);
  assert.equal(isPointClipped([-10, 0, 0], planesXFlipped), true);

  // Also test THREE.Plane-like object shape ({ normal: {x,y,z}, constant })
  const threeLikePlanes = [{ normal: { x: 0, y: -1, z: 0 }, constant: 5 }];
  assert.equal(isPointClipped([0, 4, 0], threeLikePlanes), false);
  assert.equal(isPointClipped([0, 6, 0], threeLikePlanes), true);
});

test("projectWorldPoint and computeCalloutLayout handle visible, clipped, hidden, and behind pins", () => {
  // Identity matrix maps world [-1, 1] directly to NDC [-1, 1]
  const identity = [
    1, 0, 0, 0,
    0, 1, 0, 0,
    0, 0, 1, 0,
    0, 0, 0, 1,
  ];
  const centerProj = projectWorldPoint([0, 0, 0], identity, 800, 600);
  assert.equal(centerProj.inFront, true);
  assert.equal(centerProj.onScreen, true);
  assert.equal(centerProj.x, 400);
  assert.equal(centerProj.y, 300);

  const behindProj = projectWorldPoint([0, 0, 2], identity, 800, 600);
  assert.equal(behindProj.inFront, false);

  const state = createReviewState();
  createCallout(state, { position: [0, 0, 0], text: "Visible pin" });
  createCallout(state, { position: [0.5, 0, 0], text: "Clipped pin" });
  createCallout(state, { position: [0, 0, 2], text: "Behind pin" });
  createCallout(state, { position: [-0.2, 0, 0], text: "Hidden pin", visible: false });

  const planes = [{ normal: [-1, 0, 0], constant: 0.2 }]; // keeps x <= 0.2
  const layout = computeCalloutLayout(
    state.callouts,
    (pt, w, h) => projectWorldPoint(pt, identity, w, h),
    planes,
    800,
    600,
    { showAll: true },
  );

  assert.equal(layout[0].visible, true);
  assert.equal(layout[0].hiddenReason, null);
  assert.equal(layout[1].visible, false);
  assert.equal(layout[1].hiddenReason, "clipped");
  assert.equal(layout[2].visible, false);
  assert.equal(layout[2].hiddenReason, "behind");
  assert.equal(layout[3].visible, false);
  assert.equal(layout[3].hiddenReason, "hidden");

  // Global showAll = false hides even the visible pin
  const layoutHidden = computeCalloutLayout(
    state.callouts,
    (pt, w, h) => projectWorldPoint(pt, identity, w, h),
    planes,
    800,
    600,
    { showAll: false },
  );
  assert.equal(layoutHidden[0].visible, false);
  assert.equal(layoutHidden[0].hiddenReason, "hidden");
});

test("drawCalloutsToCanvas2D renders visible callouts with fillText and scales cleanly", () => {
  const texts = [];
  const calls = [];
  const mockCtx = {
    save() { calls.push("save"); },
    restore() { calls.push("restore"); },
    beginPath() {},
    closePath() {},
    moveTo() {},
    lineTo() {},
    quadraticCurveTo() {},
    arc() { calls.push("arc"); },
    fill() {},
    stroke() { calls.push("stroke"); },
    measureText(s) { return { width: s.length * 8 }; },
    fillText(text, x, y) { texts.push({ text, x, y }); },
  };

  const layout = [
    {
      id: "callout-1",
      index: 1,
      text: "Check draft angle",
      visible: true,
      hiddenReason: null,
      anchorX: 300,
      anchorY: 200,
      attachX: 340,
      attachY: 170,
      boxX: 340,
      boxY: 155,
      boxW: 180,
      boxH: 30,
    },
    {
      id: "callout-2",
      index: 2,
      text: "Clipped note",
      visible: false,
      hiddenReason: "clipped",
    },
  ];

  drawCalloutsToCanvas2D(mockCtx, layout, 1920, 1080);
  assert.equal(calls.includes("save"), true);
  assert.equal(calls.includes("restore"), true);
  assert.equal(calls.includes("arc"), true);
  assert.equal(texts.length, 2);
  assert.equal(texts[0].text, "1. Check draft angle");
  assert.equal(texts[1].text, "1");
});

test("JSON export/import round-trip preserves views and callouts and rejects malformed files", () => {
  const state = createReviewState();
  const sec = createSectionState();
  sec.open = true;
  sec.axes.z.enabled = true;
  sec.axes.z.slider = 250;

  createSavedView(state, {
    name: "Section Z inspection",
    pose: SAMPLE_POSE,
    projection: "orthographic",
    section: captureSectionSnapshot(sec),
    explodedScale: 1.25,
  });
  createCallout(state, {
    position: [10, 20, 30],
    normal: [0, 0, 1],
    text: "Rib wall thickness",
    visible: true,
  });
  createCallout(state, {
    position: [-5, 4, 2],
    text: "Hidden reference",
    visible: false,
  });

  const json = serializeReviewJson(state, { modelName: "housing.CATPart" });
  const parsed = parseReviewJson(json);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.modelName, "housing.CATPart");
  assert.equal(parsed.views.length, 1);
  assert.equal(parsed.views[0].name, "Section Z inspection");
  assert.equal(parsed.views[0].projection, "orthographic");
  assert.equal(parsed.views[0].explodedScale, 1.25);
  assert.equal(parsed.views[0].section.open, true);
  assert.equal(parsed.views[0].section.axes.z.enabled, true);
  assert.equal(parsed.views[0].section.axes.z.slider, 250);
  assert.equal(parsed.callouts.length, 2);
  assert.equal(parsed.callouts[0].text, "Rib wall thickness");
  assert.equal(parsed.callouts[1].visible, false);

  const restored = createReviewState();
  assert.equal(applyImportedReview(restored, parsed), true);
  assert.equal(restored.views.length, 1);
  assert.equal(restored.callouts.length, 2);

  // Malformed JSON and schema validation failures
  assert.equal(parseReviewJson("{bad json").ok, false);
  assert.equal(parseReviewJson("").ok, false);
  assert.equal(parseReviewJson(JSON.stringify({ schema: "other", version: 1, views: [], callouts: [] })).ok, false);
  assert.equal(parseReviewJson(JSON.stringify({ schema: REVIEW_SCHEMA_NAME, version: 99, views: [], callouts: [] })).ok, false);
  assert.equal(
    parseReviewJson(JSON.stringify({
      schema: REVIEW_SCHEMA_NAME,
      version: REVIEW_SCHEMA_VERSION,
      views: [{ name: "Bad", pose: { az: 0, pol: 0, radius: -5, target: [0, 0, 0] } }],
      callouts: [],
    })).ok,
    false,
  );
  assert.equal(
    parseReviewJson(JSON.stringify({
      schema: REVIEW_SCHEMA_NAME,
      version: REVIEW_SCHEMA_VERSION,
      views: [],
      callouts: [{ position: [1, "bad", 3], text: "hi" }],
    })).ok,
    false,
  );
});
