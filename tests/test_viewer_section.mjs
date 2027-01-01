import assert from "node:assert/strict";
import test from "node:test";
import * as THREE from "../site/viewer/three.module.min.js";
import {
  SLIDER_MID,
  applyDecodedCut,
  buildClippingPlanes,
  computePlaneParams,
  createSectionState,
  decodeSectionCut,
  displayOffsetToMm,
  displayUnitToOffset,
  encodeSectionCut,
  formatOffset,
  formatSectionOffset,
  formatSectionValueText,
  mmToDisplayOffset,
  offsetToDisplayUnit,
  offsetToSlider,
  resetSectionState,
  resolveAxisOffset,
  sliderToOffset,
} from "../site/viewer/section.js";

test("default section state starts closed with X enabled at midpoint and Y/Z disabled", () => {
  const s = createSectionState();
  assert.equal(s.open, false);
  assert.equal(s.showPlanes, true);
  assert.equal(s.axes.x.enabled, true);
  assert.equal(s.axes.y.enabled, false);
  assert.equal(s.axes.z.enabled, false);
  assert.equal(s.axes.x.flipped, false);
  assert.equal(s.axes.x.slider, SLIDER_MID);
  assert.deepEqual(buildClippingPlanes(s, { center: { x: 0, y: 0, z: 0 }, radius: 10 }, THREE), []);
});

test("slider <-> offset conversion round-trips across fit bounds", () => {
  assert.equal(sliderToOffset(0, 10, 50), -40);
  assert.equal(sliderToOffset(500, 10, 50), 10);
  assert.equal(sliderToOffset(1000, 10, 50), 60);
  assert.equal(offsetToSlider(-40, 10, 50), 0);
  assert.equal(offsetToSlider(10, 10, 50), 500);
  assert.equal(offsetToSlider(60, 10, 50), 1000);
  assert.equal(offsetToSlider(999, 10, 50), 1000);
  assert.equal(offsetToSlider(-999, 10, 50), 0);
});

test("flipping a plane reverses the visible half-space at the exact same coordinate", () => {
  const fit = { center: { x: 0, y: 0, z: 0 }, radius: 100 };
  const s = createSectionState();
  s.open = true;
  s.axes.x.offset = 14.5;
  const [unflipped] = buildClippingPlanes(s, fit, THREE);
  assert.ok(unflipped.distanceToPoint(new THREE.Vector3(10, 0, 0)) > 0);
  assert.ok(unflipped.distanceToPoint(new THREE.Vector3(20, 0, 0)) < 0);
  assert.equal(unflipped.distanceToPoint(new THREE.Vector3(14.5, 0, 0)), 0);

  s.axes.x.flipped = true;
  const [flipped] = buildClippingPlanes(s, fit, THREE);
  assert.ok(flipped.distanceToPoint(new THREE.Vector3(10, 0, 0)) < 0);
  assert.ok(flipped.distanceToPoint(new THREE.Vector3(20, 0, 0)) > 0);
  assert.equal(flipped.distanceToPoint(new THREE.Vector3(14.5, 0, 0)), 0);
});

test("multi-axis planes clip simultaneously across X, Y, and Z", () => {
  const fit = { center: { x: 0, y: 0, z: 0 }, radius: 50 };
  const s = createSectionState();
  s.open = true;
  s.axes.x = { enabled: true, flipped: true, slider: 500, offset: 0 };
  s.axes.y = { enabled: true, flipped: false, slider: 500, offset: 0 };
  s.axes.z = { enabled: true, flipped: false, slider: 500, offset: 0 };

  const planes = buildClippingPlanes(s, fit, THREE);
  assert.equal(planes.length, 3);
  const inside = new THREE.Vector3(5, -5, -5);
  const outsideX = new THREE.Vector3(-5, -5, -5);
  const outsideZ = new THREE.Vector3(5, -5, 5);
  assert.equal(planes.every((p) => p.distanceToPoint(inside) >= 0), true);
  assert.equal(planes.every((p) => p.distanceToPoint(outsideX) >= 0), false);
  assert.equal(planes.every((p) => p.distanceToPoint(outsideZ) >= 0), false);
});

test("resetSectionState restores midpoint offsets, directions, and defaults while preserving open state", () => {
  const s = createSectionState();
  s.open = true;
  s.axes.x = { enabled: true, flipped: true, slider: 720, offset: 22 };
  s.axes.y = { enabled: true, flipped: true, slider: 200, offset: -30 };
  s.axes.z = { enabled: true, flipped: false, slider: 810, offset: 31 };
  resetSectionState(s);
  assert.equal(s.open, true);
  assert.deepEqual(s.axes.x, { enabled: true, flipped: false, slider: 500, offset: null });
  assert.deepEqual(s.axes.y, { enabled: false, flipped: false, slider: 500, offset: null });
  assert.deepEqual(s.axes.z, { enabled: false, flipped: false, slider: 500, offset: null });
});

test("URL encode/decode supports multi-axis flipped cuts and legacy single-plane cut=x:500", () => {
  const s = createSectionState();
  s.open = true;
  assert.equal(encodeSectionCut(s), "x:500");

  s.axes.x = { enabled: true, flipped: true, slider: 580, offset: null };
  s.axes.z = { enabled: true, flipped: false, slider: 420, offset: null };
  const encoded = encodeSectionCut(s);
  assert.equal(encoded, "-x:580,z:420");

  const restored = createSectionState();
  assert.equal(applyDecodedCut(restored, decodeSectionCut(encoded)), true);
  assert.equal(restored.open, true);
  assert.equal(restored.axes.x.enabled, true);
  assert.equal(restored.axes.x.flipped, true);
  assert.equal(restored.axes.x.slider, 580);
  assert.equal(restored.axes.y.enabled, false);
  assert.equal(restored.axes.z.enabled, true);
  assert.equal(restored.axes.z.flipped, false);
  assert.equal(restored.axes.z.slider, 420);

  // Legacy single-plane format
  const legacy = createSectionState();
  assert.equal(applyDecodedCut(legacy, decodeSectionCut("z:250")), true);
  assert.equal(legacy.open, true);
  assert.equal(legacy.axes.x.enabled, false);
  assert.equal(legacy.axes.y.enabled, false);
  assert.equal(legacy.axes.z.enabled, true);
  assert.equal(legacy.axes.z.flipped, false);
  assert.equal(legacy.axes.z.slider, 250);

  // Invalid inputs return null
  assert.equal(decodeSectionCut(""), null);
  assert.equal(decodeSectionCut("w:500"), null);
  assert.equal(decodeSectionCut("x:abc"), null);
});

test("computePlaneParams, resolveAxisOffset, and formatOffset handle edge values", () => {
  assert.deepEqual(computePlaneParams("y", 12, false), { normal: [0, -1, 0], constant: 12, offset: 12 });
  assert.deepEqual(computePlaneParams("y", 12, true), { normal: [0, 1, 0], constant: -12, offset: 12 });
  assert.equal(resolveAxisOffset({ slider: 500, offset: 14.5 }, "x", { center: { x: 0 }, radius: 100 }), 14.5);
  assert.equal(formatOffset(-0), "0.0");
  assert.equal(formatOffset(14.5), "14.5");
  assert.equal(formatOffset(-6.25), "-6.25");
});

test("formatSectionValueText formats model coordinates with units for slider aria-valuetext", () => {
  assert.equal(formatSectionValueText(0), "0.0 mm");
  assert.equal(formatSectionValueText(-0), "0.0 mm");
  assert.equal(formatSectionValueText(14.5), "14.5 mm");
  assert.equal(formatSectionValueText(-6.25), "-6.25 mm");
  assert.equal(formatSectionValueText(125.43), "125.4 mm");
  assert.equal(formatSectionValueText(Number.NaN), "0.0 mm");
  assert.equal(formatSectionValueText(Number.POSITIVE_INFINITY), "0.0 mm");
  assert.equal(formatSectionValueText(Number.NEGATIVE_INFINITY), "0.0 mm");
  assert.equal(formatSectionValueText(14.5, "in"), "14.5 in");
  assert.equal(formatSectionValueText(14.5, ""), "14.5");
});

test("resetSectionState restores showPlanes to true and clears stale state across model switches", () => {
  const bigFit = { center: { x: 0, y: 0, z: 0 }, radius: 300 };
  const smallFit = { center: { x: 5, y: -3, z: 2 }, radius: 20 };

  const s = createSectionState();
  s.open = true;
  s.showPlanes = false;
  s.axes.x = { enabled: true, flipped: false, slider: offsetToSlider(250, bigFit.center.x, bigFit.radius), offset: 250.0 };
  s.axes.y = { enabled: true, flipped: true, slider: offsetToSlider(-150, bigFit.center.y, bigFit.radius), offset: -150.0 };
  s.axes.z = { enabled: true, flipped: false, slider: 750, offset: 150.0 };

  // Simulate clearScene() on model switch
  s.open = false;
  resetSectionState(s);

  assert.equal(s.open, false);
  assert.equal(s.showPlanes, true);
  assert.deepEqual(s.axes.x, { enabled: true, flipped: false, slider: SLIDER_MID, offset: null });
  assert.deepEqual(s.axes.y, { enabled: false, flipped: false, slider: SLIDER_MID, offset: null });
  assert.deepEqual(s.axes.z, { enabled: false, flipped: false, slider: SLIDER_MID, offset: null });

  // Reopening Section cut on the smaller model resolves X to the new midpoint
  s.open = true;
  assert.equal(resolveAxisOffset(s.axes.x, "x", smallFit), 5);
  const planes = buildClippingPlanes(s, smallFit, THREE);
  assert.equal(planes.length, 1);
  assert.equal(planes[0].constant, 5);
});

test("resetSectionState restores showPlanes to true while keeping panel open on Reset click", () => {
  const s = createSectionState();
  s.open = true;
  s.showPlanes = false;
  s.axes.x.enabled = false;
  resetSectionState(s);
  assert.equal(s.open, true);
  assert.equal(s.showPlanes, true);
  assert.equal(s.axes.x.enabled, true);
});

test("unit conversion helpers convert offsets accurately across mm, cm, and in", () => {
  assert.equal(offsetToDisplayUnit(12.7, "mm"), 12.7);
  assert.ok(Math.abs(offsetToDisplayUnit(14.5, "cm") - 1.45) < 1e-12);
  assert.ok(Math.abs(offsetToDisplayUnit(12.7, "in") - 0.5) < 1e-12);
  assert.equal(offsetToDisplayUnit(14.5, "unknown"), 14.5);

  assert.equal(displayUnitToOffset(12.7, "mm"), 12.7);
  assert.ok(Math.abs(displayUnitToOffset(1.45, "cm") - 14.5) < 1e-12);
  assert.ok(Math.abs(displayUnitToOffset(0.5, "in") - 12.7) < 1e-12);
  assert.equal(displayUnitToOffset(14.5, "unknown"), 14.5);

  // Round-trip across units preserves canonical mm value
  for (const unit of ["mm", "cm", "in"]) {
    const displayed = offsetToDisplayUnit(-38.1, unit);
    const backMm = displayUnitToOffset(displayed, unit);
    assert.ok(Math.abs(backMm - -38.1) < 1e-12, `round-trip failed for ${unit}`);
  }
});

test("exact-offset URL encode/decode round-trips with zero quantization drift and preserves legacy tokens", () => {
  const fit = { center: { x: 0, y: 0, z: 0 }, radius: 100 };
  const s = createSectionState();
  s.open = true;
  s.axes.x = {
    enabled: true,
    flipped: false,
    slider: offsetToSlider(14.5, fit.center.x, fit.radius),
    offset: 14.5,
  };
  s.axes.y = {
    enabled: true,
    flipped: true,
    slider: offsetToSlider(-6.25, fit.center.y, fit.radius),
    offset: -6.25,
  };
  s.axes.z = {
    enabled: true,
    flipped: false,
    slider: 250,
    offset: null,
  };

  const encoded = encodeSectionCut(s);
  assert.equal(encoded, "x:573@14.5,-y:469@-6.25,z:250");

  const decoded = decodeSectionCut(encoded);
  assert.ok(decoded);
  const restored = createSectionState();
  assert.equal(applyDecodedCut(restored, decoded), true);
  assert.equal(resolveAxisOffset(restored.axes.x, "x", fit), 14.5);
  assert.equal(resolveAxisOffset(restored.axes.y, "y", fit), -6.25);
  assert.equal(restored.axes.y.flipped, true);
  assert.equal(restored.axes.z.offset, null);
  assert.equal(restored.axes.z.slider, 250);
  assert.equal(resolveAxisOffset(restored.axes.z, "z", fit), -50);

  // Legacy tick-only token still decodes with offset = null
  const legacy = decodeSectionCut("z:250");
  assert.deepEqual(legacy, {
    z: { enabled: true, flipped: false, slider: 250, offset: null },
  });

  // Invalid @offset tokens return null
  assert.equal(decodeSectionCut("x:573@"), null);
  assert.equal(decodeSectionCut("x:573@abc"), null);
  assert.equal(decodeSectionCut("x:573@NaN"), null);
  assert.equal(decodeSectionCut("x:573@14.5.2"), null);
});

test("resetSectionState clears finite world-unit offsets so resolveAxisOffset recomputes from new model bounds", () => {
  const s = createSectionState();
  s.open = true;
  s.showPlanes = false;
  s.axes.x = { enabled: true, flipped: true, slider: 750, offset: 42.5 };
  s.axes.y = { enabled: true, flipped: true, slider: 250, offset: -18.25 };
  s.axes.z = { enabled: true, flipped: false, slider: 900, offset: 99.0 };

  const newFit = { center: { x: 110, y: 210, z: 310 }, radius: 20 };
  assert.equal(resolveAxisOffset(s.axes.x, "x", newFit), 42.5);

  resetSectionState(s);
  assert.equal(s.open, true);
  assert.equal(s.showPlanes, true);
  assert.equal(s.axes.x.offset, null);
  assert.equal(s.axes.y.offset, null);
  assert.equal(s.axes.z.offset, null);
  assert.equal(resolveAxisOffset(s.axes.x, "x", newFit), 110);
  assert.equal(resolveAxisOffset(s.axes.y, "y", newFit), 210);
  assert.equal(resolveAxisOffset(s.axes.z, "z", newFit), 310);
});

test("section offset unit conversions round-trip accurately between display units and internal mm", () => {
  // User types 1.5 in -> internal 38.1 mm -> slider moves accurately -> switching back to mm shows 38.1
  const mmFromIn = displayOffsetToMm(1.5, "in");
  assert.ok(Math.abs(mmFromIn - 38.1) < 1e-9);
  assert.equal(formatSectionOffset(mmFromIn, "in"), "1.5");
  assert.equal(formatSectionOffset(mmFromIn, "mm"), "38.1");
  assert.equal(formatSectionOffset(mmFromIn, "cm"), "3.81");

  // Slider reflects internal mm coordinate regardless of display unit
  const slider = offsetToSlider(mmFromIn, 0, 50); // range [-50, 50] -> (38.1 + 50)/100 * 1000 = 881
  assert.equal(slider, 881);

  // cm conversion
  const mmFromCm = displayOffsetToMm(-2.5, "cm");
  assert.ok(Math.abs(mmFromCm - -25) < 1e-9);
  assert.ok(Math.abs(mmToDisplayOffset(-25, "cm") - -2.5) < 1e-9);
  assert.equal(formatSectionOffset(-25, "cm"), "-2.5");
  assert.equal(formatSectionOffset(-25, "mm"), "-25.0");

  // Unknown unit falls back safely to mm
  assert.equal(displayOffsetToMm(12.5, "unknown"), 12.5);
  assert.equal(mmToDisplayOffset(12.5, "unknown"), 12.5);
});
