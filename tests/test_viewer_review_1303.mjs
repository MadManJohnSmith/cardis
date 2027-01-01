/* Web viewer review findings #1303 (items 1, 2, 3 and 7). */

import assert from "node:assert/strict";
import { test } from "node:test";

import * as THREE from "../site/viewer/three.module.min.js";
import { AssemblyScene, STATUS_UNDECODABLE } from "../site/viewer/assembly_scene.js";
import { AssemblyUI } from "../site/viewer/assembly_ui.js";
import { VirtualFileCatalog } from "../site/viewer/catalog.js";
import { createMinimalDocument } from "./helpers/mock_dom.mjs";

const identity = (name, status = "identity") => ({
  instance_name: `${name}.1`,
  part_number: name,
  placement_status: status,
});

function triangle() {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute(
    "position",
    new THREE.BufferAttribute(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]), 3),
  );
  return geometry;
}

function catalogOf(...names) {
  const catalog = new VirtualFileCatalog();
  for (const name of names) {
    catalog.register({ name, bytes: new Uint8Array([1, 2, 3]) });
  }
  return catalog;
}

test("no visibility path shows an instance without a spatial placement", () => {
  const scene = new AssemblyScene();
  scene.addInstance(identity("A", STATUS_UNDECODABLE), { geometry: triangle() });
  scene.addInstance(identity("B"), { geometry: triangle() });
  const hidden = scene.getInstance("A.1");

  scene.setInstanceVisibility("A.1", true);
  assert.equal(hidden.visible, false);
  assert.equal(scene.toggleInstanceVisibility("A.1"), false);
  scene.isolateInstance("A.1");
  assert.equal(hidden.visible, false);
  assert.equal(scene.getInstance("B.1").visible, true, "nothing is isolated");
});

test("tree controls are disabled for an undecodable instance", () => {
  const doc = createMinimalDocument();
  const container = doc.createElement("div");
  const scene = new AssemblyScene();
  const ui = new AssemblyUI({ document: doc, treeContainer: container, scene });
  const record = identity("A", STATUS_UNDECODABLE);
  scene.addInstance(record, { geometry: triangle() });
  ui.setAssembly({ instances: [record] }, catalogOf("A.CATPart"));

  const row = ui.rowCache.get("A.1");
  assert.equal(row.visBtn.disabled, true);
  assert.equal(row.isoBtn.disabled, true);
  assert.equal(ui.setInstanceVisibility("A.1", true), false);
  ui.showAll();
  assert.equal(ui.getInstanceVisibility("A.1"), false);
});

test("the tree shows the status the scene reached for a failed decode", async () => {
  const doc = createMinimalDocument();
  const container = doc.createElement("div");
  const scene = new AssemblyScene();
  const ui = new AssemblyUI({ document: doc, treeContainer: container, scene });
  const productDoc = { instances: [identity("A")] };
  const catalog = catalogOf("A.CATPart");
  await scene.loadAssembly(productDoc, catalog, {
    decodeExport: () => {
      throw new Error("boom");
    },
  });
  ui.setAssembly(productDoc, catalog);

  assert.equal(ui.instanceMap.get("A.1").placement_status, STATUS_UNDECODABLE);
  assert.match(ui.instanceMap.get("A.1").classification_detail, /boom/);
});

test("a decode with no triangles is not a placed instance", async () => {
  const scene = new AssemblyScene();
  const counts = await scene.loadAssembly(
    { instances: [identity("A")] },
    catalogOf("A.CATPart"),
    {
      decodeExport: () => ({
        vertices: new Float32Array(0),
        triangles: new Uint32Array(0),
      }),
    },
  );
  assert.equal(counts.undecodableInstances, 1);
  assert.equal(counts.uniqueGeometries, 0);
  assert.equal(scene.getInstance("A.1").visible, false);
});

test("a part number with a dot binds to the file of the full name", () => {
  const both = catalogOf("Bracket.CATPart", "Bracket.v2.CATPart");
  assert.equal(both.resolvePart("Bracket.v2").name, "Bracket.v2.CATPart");
  assert.equal(both.resolvePart("bracket.V2").name, "Bracket.v2.CATPart");
  assert.equal(both.resolvePart("Bracket").name, "Bracket.CATPart");

  const stemOnly = catalogOf("Bracket.CATPart");
  assert.equal(stemOnly.resolvePart("Bracket.v2").name, "Bracket.CATPart");

  const product = catalogOf("Wheel.CATProduct");
  assert.equal(product.resolvePart("Wheel.CATPart"), null);
});
