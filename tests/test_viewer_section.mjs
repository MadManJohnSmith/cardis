import assert from "node:assert/strict";
import test from "node:test";
import * as THREE from "../site/viewer/three.module.min.js";
import {
  DEFAULT_CAP_COLOR,
  SLIDER_MID,
  applyDecodedCut,
  buildClippingPlanes,
  computePlaneParams,
  createSectionState,
  decodeSectionCut,
  encodeSectionCut,
  formatOffset,
  normalizeCapColor,
  offsetToSlider,
  resetSectionState,
  resolveAxisOffset,
  sliderToOffset,
} from "../site/viewer/section.js";
import { capQuadRotation, createSectionCapManager } from "../site/viewer/section_caps.js";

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

test("default section state enables solid caps, disables hatching, and resets cap settings cleanly", () => {
  const s = createSectionState();
  assert.equal(s.showCaps, true);
  assert.equal(s.showHatching, false);
  assert.equal(s.capColor, DEFAULT_CAP_COLOR);
  assert.equal(normalizeCapColor("#3366AA"), "#3366aa");
  assert.equal(normalizeCapColor("bad-color"), DEFAULT_CAP_COLOR);

  s.open = true;
  s.showCaps = false;
  s.showHatching = true;
  s.capColor = "#224466";
  resetSectionState(s);
  assert.equal(s.open, true);
  assert.equal(s.showCaps, true);
  assert.equal(s.showHatching, false);
  assert.equal(s.capColor, DEFAULT_CAP_COLOR);
});

test("URL encode/decode preserves cap, hatching, and cap color while staying backward compatible", () => {
  const s = createSectionState();
  s.open = true;
  s.axes.x = { enabled: true, flipped: false, slider: 500, offset: null };
  s.axes.y = { enabled: true, flipped: true, slider: 350, offset: null };
  s.showCaps = true;
  s.showHatching = true;
  s.capColor = "#336699";

  const encoded = encodeSectionCut(s);
  assert.equal(encoded, "x:500,-y:350,hatch:1,color:336699");

  const restored = createSectionState();
  assert.equal(applyDecodedCut(restored, decodeSectionCut(encoded)), true);
  assert.equal(restored.open, true);
  assert.equal(restored.showCaps, true);
  assert.equal(restored.showHatching, true);
  assert.equal(restored.capColor, "#336699");
  assert.equal(restored.axes.x.enabled, true);
  assert.equal(restored.axes.y.enabled, true);
  assert.equal(restored.axes.y.flipped, true);
  assert.equal(restored.axes.y.slider, 350);

  // Cap disabled round-trip
  s.showCaps = false;
  s.showHatching = false;
  s.capColor = DEFAULT_CAP_COLOR;
  const noCapEncoded = encodeSectionCut(s);
  assert.equal(noCapEncoded, "x:500,-y:350,cap:0");
  const restoredNoCap = createSectionState();
  assert.equal(applyDecodedCut(restoredNoCap, decodeSectionCut(noCapEncoded)), true);
  assert.equal(restoredNoCap.showCaps, false);
  assert.equal(restoredNoCap.showHatching, false);
  assert.equal(restoredNoCap.capColor, DEFAULT_CAP_COLOR);

  // Legacy cut string restores default cap/hatching/color
  const legacy = createSectionState();
  legacy.showCaps = false;
  legacy.showHatching = true;
  legacy.capColor = "#112233";
  assert.equal(applyDecodedCut(legacy, decodeSectionCut("-x:580,z:420")), true);
  assert.equal(legacy.showCaps, true);
  assert.equal(legacy.showHatching, false);
  assert.equal(legacy.capColor, DEFAULT_CAP_COLOR);

  // Invalid metadata tokens or metadata without axes return null
  assert.equal(decodeSectionCut("cap:0"), null);
  assert.equal(decodeSectionCut("x:500,cap:2"), null);
  assert.equal(decodeSectionCut("x:500,hatch:yes"), null);
  assert.equal(decodeSectionCut("x:500,color:xyz"), null);
});

test("capQuadRotation orients each cap quad outward from the kept half-space", () => {
  for (const axis of ["x", "y", "z"]) {
    for (const flipped of [false, true]) {
      const { normal } = computePlaneParams(axis, 0, flipped);
      const [rx, ry, rz] = capQuadRotation(axis, flipped);
      const q = new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, rz));
      const quadNormal = new THREE.Vector3(0, 0, 1).applyQuaternion(q);
      assert.ok(Math.abs(quadNormal.x + normal[0]) < 1e-6);
      assert.ok(Math.abs(quadNormal.y + normal[1]) < 1e-6);
      assert.ok(Math.abs(quadNormal.z + normal[2]) < 1e-6);
    }
  }
});

test("createSectionCapManager renders per-axis stencil passes, clips multi-axis caps cleanly, and disposes resources", () => {
  const manager = createSectionCapManager(THREE);
  const fit = { center: new THREE.Vector3(0, 0, 0), radius: 10 };
  const state = createSectionState();
  state.open = true;
  state.showCaps = true;
  state.showHatching = true;
  state.capColor = "#4477aa";
  state.axes.x = { enabled: true, flipped: false, slider: 500, offset: 0 };
  state.axes.y = { enabled: true, flipped: true, slider: 500, offset: 2 };

  const sourceGeom = new THREE.BoxGeometry(4, 4, 4);
  let sourceGeomDisposed = false;
  const origDispose = sourceGeom.dispose.bind(sourceGeom);
  sourceGeom.dispose = () => {
    sourceGeomDisposed = true;
    origDispose();
  };
  const solidMat = new THREE.MeshBasicMaterial();
  const ghostMat = new THREE.MeshBasicMaterial();
  const root = new THREE.Group();
  const solidMesh = new THREE.Mesh(sourceGeom, solidMat);
  const ghostMesh = new THREE.Mesh(sourceGeom, ghostMat);
  const hiddenMesh = new THREE.Mesh(sourceGeom, solidMat);
  hiddenMesh.visible = false;
  root.add(solidMesh, ghostMesh, hiddenMesh);
  root.updateMatrixWorld(true);

  const calls = [];
  const fakeRenderer = {
    clippingPlanes: ["sentinel"],
    autoClear: true,
    clearStencil() {
      calls.push({ type: "clearStencil" });
    },
    render(sc) {
      calls.push({
        type: "render",
        sceneName: sc.name,
        planeCount: this.clippingPlanes.length,
        side: sc.overrideMaterial ? sc.overrideMaterial.side : null,
      });
    },
  };
  const camera = new THREE.PerspectiveCamera();

  // Disabled caps should be a no-op
  state.showCaps = false;
  assert.equal(manager.render(fakeRenderer, camera, state, fit, [root], new Set([ghostMat])), false);
  assert.equal(calls.length, 0);

  // Enabled 2-axis caps: each axis clears stencil, runs Back+Front clipped by [plane_i], then cap clipped by [otherPlane]
  state.showCaps = true;
  assert.equal(manager.render(fakeRenderer, camera, state, fit, [root], new Set([ghostMat])), true);
  assert.equal(manager.isInitialized, true);
  assert.equal(manager.getPooledStencilCount(), 1); // excludes ghostMesh and hiddenMesh
  assert.deepEqual(fakeRenderer.clippingPlanes, ["sentinel"]);
  assert.equal(fakeRenderer.autoClear, true);

  // 2 axes * (1 clearStencil + 2 stencil renders + 1 cap render) = 8 calls
  assert.equal(calls.length, 8);
  assert.equal(calls[0].type, "clearStencil");
  assert.equal(calls[1].sceneName, "SectionStencilScene");
  assert.equal(calls[1].planeCount, 1);
  assert.equal(calls[1].side, THREE.BackSide);
  assert.equal(calls[2].sceneName, "SectionStencilScene");
  assert.equal(calls[2].planeCount, 1);
  assert.equal(calls[2].side, THREE.FrontSide);
  assert.equal(calls[3].sceneName, "SectionCapScene");
  assert.equal(calls[3].planeCount, 1); // clipped by the OTHER active plane

  // Verify shader uniforms updated
  const caps = manager.getCapMeshes();
  assert.equal(caps.x.material.uniforms.uHatchEnabled.value, 1.0);
  assert.equal(caps.x.material.uniforms.uCapColor.value.getHexString(), "4477aa");

  // Dispose cleans up cap resources without disposing source scene geometry
  manager.dispose();
  assert.equal(manager.isInitialized, false);
  assert.equal(manager.getPooledStencilCount(), 0);
  assert.deepEqual(manager.getCapMeshes(), {});
  assert.equal(sourceGeomDisposed, false);

  // Clean up test source resources
  origDispose();
  solidMat.dispose();
  ghostMat.dispose();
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
  assert.equal(s.showPlanes, false);
  assert.equal(s.axes.x.offset, null);
  assert.equal(s.axes.y.offset, null);
  assert.equal(s.axes.z.offset, null);
  assert.equal(resolveAxisOffset(s.axes.x, "x", newFit), 110);
  assert.equal(resolveAxisOffset(s.axes.y, "y", newFit), 210);
  assert.equal(resolveAxisOffset(s.axes.z, "z", newFit), 310);
});
