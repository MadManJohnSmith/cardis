/* Unit tests for site/viewer/orientation_gizmo.js and the six-face
   preset extensions in site/viewer/cadviews.js.
   Pure ES module tests over the pinned three.js — run via:
   node --test tests/test_viewer_orientation_gizmo.mjs */

import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import {
  CATIA_VIEW_PRESETS,
  VIEW_NAMES,
  catiaToWorld,
  resolvePreset,
} from "../site/viewer/cadviews.js";
import {
  CUBE_FACES,
  GIZMO_MARGIN_PX,
  GIZMO_SIZE_PX,
  bindGizmoFaceControls,
  createOrientationGizmo,
  createOriginAxesGroup,
  getGizmoViewportRect,
} from "../site/viewer/orientation_gizmo.js";

const EPS = 1e-6;

function vecClose(actual, expected, label) {
  assert.ok(
    Math.abs(actual.x - expected[0]) < EPS &&
      Math.abs(actual.y - expected[1]) < EPS &&
      Math.abs(actual.z - expected[2]) < EPS,
    `${label}: got (${actual.x}, ${actual.y}, ${actual.z}), expected ${expected}`,
  );
}

test("six-face presets resolve in part and assembly modes alongside all 7 VIEW_NAMES toolbar buttons", () => {
  assert.deepEqual(VIEW_NAMES, ["iso", "front", "back", "top", "bottom", "left", "right"]);
  for (const face of CUBE_FACES) {
    assert.ok(CATIA_VIEW_PRESETS[face], `preset ${face} exists`);
  }

  // Part mode: raw CATIA Z-up.
  vecClose(resolvePreset("back", "part").dir, [0, -1, 0], "part back dir");
  vecClose(resolvePreset("back", "part").up, [0, 0, 1], "part back up");
  vecClose(resolvePreset("left", "part").dir, [-1, 0, 0], "part left dir");
  vecClose(resolvePreset("left", "part").up, [0, 0, 1], "part left up");
  vecClose(resolvePreset("bottom", "part").dir, [0, 0, -1], "part bottom dir");
  vecClose(resolvePreset("bottom", "part").up, [0, -1, 0], "part bottom up");

  // Assembly mode: R_X(-pi/2) maps CATIA (x, y, z) -> world (x, z, -y).
  vecClose(resolvePreset("back", "assembly").dir, [0, 0, 1], "assembly back dir");
  vecClose(resolvePreset("back", "assembly").up, [0, 1, 0], "assembly back up");
  vecClose(resolvePreset("left", "assembly").dir, [-1, 0, 0], "assembly left dir");
  vecClose(resolvePreset("left", "assembly").up, [0, 1, 0], "assembly left up");
  vecClose(resolvePreset("bottom", "assembly").dir, [0, -1, 0], "assembly bottom dir");
  vecClose(resolvePreset("bottom", "assembly").up, [0, 0, 1], "assembly bottom up");
});

test("orientation gizmo maps face normals through catiaToWorld in part and assembly modes", () => {
  const gizmo = createOrientationGizmo({ mode: "part" });
  assert.equal(gizmo.getMode(), "part");

  for (const face of CUBE_FACES) {
    const expected = catiaToWorld(CATIA_VIEW_PRESETS[face].dir, "part").normalize();
    vecClose(
      gizmo.getFaceWorldNormal(face),
      [expected.x, expected.y, expected.z],
      `part face ${face} normal`,
    );
  }

  gizmo.setMode("assembly");
  assert.equal(gizmo.getMode(), "assembly");

  for (const face of CUBE_FACES) {
    const expected = catiaToWorld(CATIA_VIEW_PRESETS[face].dir, "assembly").normalize();
    vecClose(
      gizmo.getFaceWorldNormal(face),
      [expected.x, expected.y, expected.z],
      `assembly face ${face} normal`,
    );
  }

  gizmo.dispose();
});

test("raycast hitTestFace picks every cube face in both part and assembly modes", () => {
  const mainCamera = new THREE.PerspectiveCamera(50, 1, 0.01, 1000);
  const gizmo = createOrientationGizmo({ mode: "part" });

  for (const mode of ["part", "assembly"]) {
    gizmo.setMode(mode);
    for (const face of CUBE_FACES) {
      const { dir, up } = resolvePreset(face, mode);
      mainCamera.up.copy(up);
      mainCamera.position.copy(dir).multiplyScalar(10);
      mainCamera.lookAt(0, 0, 0);
      mainCamera.updateMatrixWorld(true);

      gizmo.syncFromCamera(mainCamera);
      assert.equal(
        gizmo.hitTestFace(0, 0),
        face,
        `${mode} mode center hit should return ${face}`,
      );
    }

    // Corner outside the cube returns null.
    assert.equal(gizmo.hitTestFace(0.98, 0.98), null, `${mode} mode far corner misses cube`);
  }

  // Hover state transitions cleanly.
  assert.equal(gizmo.setHoverFace("top"), true);
  assert.equal(gizmo.setHoverFace("top"), false);
  assert.equal(gizmo.setHoverFace(null), true);
  assert.equal(gizmo.setHoverFace(null), false);

  gizmo.dispose();
});

test("createOriginAxesGroup scales with model radius and maps axes per mode", () => {
  const small = createOriginAxesGroup(4, "part");
  const large = createOriginAxesGroup(40, "part");

  assert.equal(small.userData.mode, "part");
  assert.ok(large.userData.axisLength > small.userData.axisLength * 9.5, "axis length scales linearly with radius");
  assert.deepEqual(small.userData.axes.X, [1, 0, 0]);
  assert.deepEqual(small.userData.axes.Y, [0, 1, 0]);
  assert.deepEqual(small.userData.axes.Z, [0, 0, 1]);

  // Verify the actual tip arrow positions reflect part-mode Z-up.
  const zArrowPart = small.getObjectByName("origin-arrow-z");
  assert.ok(zArrowPart, "part mode has Z arrow");
  assert.ok(zArrowPart.position.z > 0 && Math.abs(zArrowPart.position.y) < EPS, "part Z points along world +Z");

  // Assembly mode applies R_X(-pi/2): CATIA Z -> world +Y, CATIA Y -> world -Z.
  const asm = createOriginAxesGroup(20, "assembly");
  assert.equal(asm.userData.mode, "assembly");
  vecClose(new THREE.Vector3(...asm.userData.axes.X), [1, 0, 0], "assembly X axis");
  vecClose(new THREE.Vector3(...asm.userData.axes.Y), [0, 0, -1], "assembly Y axis");
  vecClose(new THREE.Vector3(...asm.userData.axes.Z), [0, 1, 0], "assembly Z axis");

  const zArrowAsm = asm.getObjectByName("origin-arrow-z");
  assert.ok(zArrowAsm, "assembly mode has Z arrow");
  assert.ok(zArrowAsm.position.y > 0 && Math.abs(zArrowAsm.position.z) < EPS, "assembly Z points along world +Y");
});

test("getGizmoViewportRect computes bottom-left rect and clamps on tiny viewports", () => {
  const normal = getGizmoViewportRect(800, 420);
  assert.deepEqual(normal, {
    x: GIZMO_MARGIN_PX,
    y: GIZMO_MARGIN_PX,
    width: GIZMO_SIZE_PX,
    height: GIZMO_SIZE_PX,
  });

  const tiny = getGizmoViewportRect(60, 60);
  assert.ok(tiny.width > 0 && tiny.width <= 60, "tiny viewport clamps gizmo size");
  assert.equal(tiny.width, tiny.height, "gizmo rect remains square");
});

test("bindGizmoFaceControls highlights cube faces on focus/blur and activates presets for all 6 faces", () => {
  const gizmo = createOrientationGizmo({ mode: "part" });
  const selected = [];
  let renderCount = 0;

  function makeFakeButton(face) {
    const listeners = new Map();
    return {
      dataset: { gizmoFace: face },
      addEventListener(type, fn) {
        if (!listeners.has(type)) listeners.set(type, []);
        listeners.get(type).push(fn);
      },
      removeEventListener(type, fn) {
        const list = listeners.get(type);
        if (!list) return;
        const idx = list.indexOf(fn);
        if (idx >= 0) list.splice(idx, 1);
      },
      dispatch(type, ev = {}) {
        for (const fn of listeners.get(type) || []) fn(ev);
      },
    };
  }

  const buttons = [...CUBE_FACES.map(makeFakeButton), makeFakeButton("unknown")];
  const overlayEl = {
    querySelectorAll(selector) {
      assert.equal(selector, "button[data-gizmo-face]");
      return buttons;
    },
  };

  const unbind = bindGizmoFaceControls(overlayEl, {
    gizmo,
    onSelectFace: (face) => selected.push(face),
    onRender: () => {
      renderCount += 1;
    },
  });

  for (let i = 0; i < CUBE_FACES.length; i += 1) {
    const face = CUBE_FACES[i];
    const btn = buttons[i];
    const prevRenders = renderCount;

    btn.dispatch("focus");
    assert.equal(renderCount, prevRenders + 1, `focus on ${face} triggers render`);
    // setHoverFace returns false when the same face is already hovered.
    assert.equal(gizmo.setHoverFace(face), false, `${face} is highlighted on focus`);

    let stopped = false;
    btn.dispatch("click", {
      stopPropagation() {
        stopped = true;
      },
    });
    assert.equal(stopped, true, `click on ${face} stops propagation to overlay raycaster`);

    btn.dispatch("blur");
    assert.equal(renderCount, prevRenders + 2, `blur on ${face} clears highlight and triggers render`);
    assert.equal(gizmo.setHoverFace(null), false, `hover face is cleared on blur from ${face}`);
  }

  // Unknown face button is ignored.
  const unknownBtn = buttons[buttons.length - 1];
  const rendersBeforeUnknown = renderCount;
  unknownBtn.dispatch("focus");
  unknownBtn.dispatch("click", { stopPropagation() {} });
  assert.equal(renderCount, rendersBeforeUnknown);

  assert.deepEqual(selected, CUBE_FACES);

  // Cleanup removes listeners cleanly.
  unbind();
  buttons[0].dispatch("click", { stopPropagation() {} });
  assert.deepEqual(selected, CUBE_FACES);

  gizmo.dispose();
});

test("orientation gizmo setUpAxis aligns TOP/BOTTOM and faces with +Z, +Y, -Z, -Y and preserves free-orbit roll", () => {
  const gizmo = createOrientationGizmo({ mode: "part" });
  vecClose(gizmo.getUpAxis(), [0, 0, 1], "default part gizmo upAxis is +Z");

  for (const [axisKey, expectedTop, expectedBottom] of [
    ["+y", [0, 1, 0], [0, -1, 0]],
    ["-y", [0, -1, 0], [0, 1, 0]],
    ["-z", [0, 0, -1], [0, 0, 1]],
    ["+z", [0, 0, 1], [0, 0, -1]],
  ]) {
    gizmo.setUpAxis(axisKey);
    vecClose(gizmo.getUpAxis(), expectedTop, `gizmo getUpAxis(${axisKey})`);
    vecClose(gizmo.getFaceWorldNormal("top"), expectedTop, `gizmo TOP normal (${axisKey})`);
    vecClose(gizmo.getFaceWorldNormal("bottom"), expectedBottom, `gizmo BOTTOM normal (${axisKey})`);
    for (const face of CUBE_FACES) {
      const expected = resolvePreset(face, "part", axisKey).dir;
      vecClose(
        gizmo.getFaceWorldNormal(face),
        [expected.x, expected.y, expected.z],
        `gizmo ${face} normal matches resolvePreset(${face}, part, ${axisKey})`,
      );
    }
  }

  // Explicit upAxis override is honored across setMode until reset with null.
  gizmo.setUpAxis("-y");
  gizmo.setMode("assembly");
  vecClose(gizmo.getFaceWorldNormal("top"), [0, -1, 0], "setMode honors explicit -Y override");
  gizmo.setUpAxis(null);
  vecClose(gizmo.getFaceWorldNormal("top"), [0, 1, 0], "setUpAxis(null) restores assembly +Y default");

  // syncFromCamera mirrors free-orbit rolled/inverted camera quaternion accurately.
  const mainCamera = new THREE.PerspectiveCamera(50, 1, 0.01, 1000);
  mainCamera.up.set(0, -1, 0);
  mainCamera.position.set(0, 0, -10);
  mainCamera.lookAt(0, 0, 0);
  mainCamera.updateMatrixWorld(true);
  gizmo.syncFromCamera(mainCamera);
  assert.ok(
    gizmo.camera.quaternion.angleTo(mainCamera.quaternion) < EPS,
    "gizmo camera copies inverted free-orbit quaternion exactly",
  );
  assert.equal(gizmo.hitTestFace(0, 0), "front", "hitTestFace still hits FRONT when camera is inverted");

  gizmo.dispose();
});

