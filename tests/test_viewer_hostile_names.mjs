/** Names read from a CATIA file must not change the structure of an export. */
import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import { buildBomData, serializeBomJson } from "../site/viewer/assembly_ui.js";
import { serializeObj } from "../site/viewer/export.js";

const geometry = new THREE.BufferGeometry();
geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]), 3));

const hostile = "part\nmtllib evil.mtl\r\nv 9 9 9";
const obj = serializeObj({
  name: hostile,
  triangleCount: 1,
  items: [{ name: hostile, geometry, matrix: new THREE.Matrix4() }],
});
const statements = obj.split(/\r\n|\r|\n/).filter((line) => line && !line.startsWith("#"));
assert.deepEqual(
  statements.map((line) => line.split(" ")[0]),
  ["o", "g", "v", "v", "v", "f"],
  "a name must not add OBJ statements",
);

const records = [
  { instance_name: "a", part_number: "__proto__" },
  { instance_name: "b", part_number: "__proto__" },
  { instance_name: "c", part_number: "constructor" },
];
const bom = buildBomData(records);
assert.deepEqual(Object.entries(bom.part_counts), [["__proto__", 2], ["constructor", 1]]);
assert.deepEqual(bom.instances.map((i) => i.quantity), [2, 2, 1]);
assert.match(serializeBomJson(records), /"__proto__": 2/);
assert.equal(Object.prototype.quantity, undefined);

console.log("ok - hostile names do not change export structure");
