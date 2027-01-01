/* Unit tests for non-mutating 3D selection highlight in AssemblyScene and
   clearSelection() / opt-out framing in AssemblyUI.
   Run via: node --test tests/test_viewer_selection_highlight.mjs */

import assert from "node:assert/strict";
import test from "node:test";
import * as THREE from "../site/viewer/three.module.min.js";
import { AssemblyScene, STATUS_PLACED } from "../site/viewer/assembly_scene.js";
import { AssemblyUI } from "../site/viewer/assembly_ui.js";
import { createMinimalDocument } from "./helpers/mock_dom.mjs";

async function buildTwoInstanceScene() {
  const threeScene = new THREE.Scene();
  const assemblyScene = new AssemblyScene(threeScene, { edgeSliceBudgetMs: 0 });
  assemblyScene.setEdges(false);
  const geom = new THREE.BoxGeometry(10, 10, 10);
  const catalog = {
    resolvePart: (partNumber) =>
      partNumber === "PartShared" ? { getGeometry: async () => ({ geometry: geom }) } : null,
  };
  const doc = {
    product_name: "Root.CATProduct",
    instances: [
      {
        instance_name: "InstA",
        part_number: "PartShared",
        placement_status: STATUS_PLACED,
        transform: [0, 0, 0, 1, 0, 0, 0],
      },
      {
        instance_name: "InstB",
        part_number: "PartShared",
        placement_status: STATUS_PLACED,
        transform: [20, 0, 0, 1, 0, 0, 0],
      },
    ],
  };
  await assemblyScene.loadAssembly(doc, catalog, { autoFrame: false });
  return { assemblyScene, doc };
}

function getInstanceMesh(assemblyScene, id) {
  let found = null;
  assemblyScene.getInstance(id).traverse((c) => {
    if (c.isMesh) found = c;
  });
  return found;
}

test("AssemblyScene.setSelectedInstance swaps material without mutating shared GeometryPool material", async () => {
  const { assemblyScene } = await buildTwoInstanceScene();
  const meshA = getInstanceMesh(assemblyScene, "InstA");
  const meshB = getInstanceMesh(assemblyScene, "InstB");
  const origMat = meshA.material;
  const origColorHex = origMat.color.getHex();

  // Both instances share the GeometryPool material initially
  assert.equal(meshA.material, meshB.material);

  // Highlight InstA
  assert.equal(assemblyScene.setSelectedInstance("InstA"), "InstA");
  assert.equal(meshA.material, assemblyScene.selectionMaterial);
  assert.equal(meshB.material, origMat, "unselected sibling keeps shared material");
  assert.equal(origMat.color.getHex(), origColorHex, "shared material was NOT mutated");

  // Switching selection to InstB restores InstA and highlights InstB
  assert.equal(assemblyScene.setSelectedInstance("InstB"), "InstB");
  assert.equal(meshA.material, origMat);
  assert.equal(meshB.material, assemblyScene.selectionMaterial);

  // Clearing selection restores InstB
  assert.equal(assemblyScene.clearSelection(), null);
  assert.equal(meshB.material, origMat);
  assert.equal(assemblyScene.getSelectedInstanceId(), null);

  assemblyScene.dispose();
});

test("AssemblyScene selection highlight coordinates cleanly with ghostOthers", async () => {
  const { assemblyScene } = await buildTwoInstanceScene();
  const meshA = getInstanceMesh(assemblyScene, "InstA");
  const meshB = getInstanceMesh(assemblyScene, "InstB");
  const origMat = meshA.material;

  // Select InstA, then ghost others around InstA
  assemblyScene.setSelectedInstance("InstA");
  assemblyScene.ghostOthers("InstA", true);
  assert.equal(meshA.material, assemblyScene.selectionMaterial);
  assert.equal(meshB.material, assemblyScene.ghostMaterial);

  // Clear ghosting while InstA is still selected -> InstA stays highlighted, InstB restores
  assemblyScene.clearGhosting();
  assert.equal(meshA.material, assemblyScene.selectionMaterial);
  assert.equal(meshB.material, origMat);

  // Ghost others around InstA, then clear selection -> InstA restores to origMat, InstB stays ghosted
  assemblyScene.ghostOthers("InstA", true);
  assemblyScene.clearSelection();
  assert.equal(meshA.material, origMat);
  assert.equal(meshB.material, assemblyScene.ghostMaterial);

  // Clear ghosting -> both back to origMat
  assemblyScene.clearGhosting();
  assert.equal(meshA.material, origMat);
  assert.equal(meshB.material, origMat);

  assemblyScene.dispose();
});

test("AssemblyUI.selectInstance syncs 3D highlight and clearSelection resets UI and scene", async () => {
  const { assemblyScene, doc } = await buildTwoInstanceScene();
  const events = [];
  const ui = new AssemblyUI({
    document: createMinimalDocument(),
    scene: assemblyScene,
    onSelectInstance: (rec, _el, opts) => {
      events.push({ id: rec ? rec.instance_name : null, frame: opts ? opts.frame : undefined });
    },
  });
  ui.setAssembly(doc);

  ui.selectInstance("InstA", { frame: false });
  assert.equal(assemblyScene.getSelectedInstanceId(), "InstA");
  assert.equal(ui.getSelectedInstance().instance_name, "InstA");
  assert.deepEqual(events[events.length - 1], { id: "InstA", frame: false });

  ui.clearSelection();
  assert.equal(assemblyScene.getSelectedInstanceId(), null);
  assert.equal(ui.getSelectedInstance(), null);
  assert.deepEqual(events[events.length - 1], { id: null, frame: false });

  assemblyScene.dispose();
});
