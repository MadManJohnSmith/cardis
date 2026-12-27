import assert from "node:assert/strict";
import { describe, it } from "node:test";

import * as THREE from "../site/viewer/three.module.min.js";
import {
  AssemblyScene,
  STATUS_IDENTITY,
  STATUS_PLACED,
  buildBufferGeometry,
} from "../site/viewer/assembly_scene.js";
import {
  collectAssemblyExport,
  collectSinglePartExport,
  serializeExport,
  serializeGLB,
  serializeOBJ,
  serializePLY,
  serializeSTL,
} from "../site/viewer/export_mesh.js";

function makeQuadMesh() {
  // 2 triangles forming a 10x20 rectangle in XY at z=0
  const vertices = new Float32Array([
    0, 0, 0,
    10, 0, 0,
    10, 20, 0,
    0, 20, 0,
  ]);
  const triangles = new Uint32Array([0, 1, 2, 0, 2, 3]);
  const triColors = new Uint8Array([255, 0, 0, 0, 128, 255]);
  return { name: "quad.CATPart", vertices, triangles, triColors };
}

function parseGLB(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  assert.equal(view.getUint32(0, true), 0x46546c67);
  assert.equal(view.getUint32(4, true), 2);
  assert.equal(view.getUint32(8, true), bytes.byteLength);
  const jsonLen = view.getUint32(12, true);
  assert.equal(view.getUint32(16, true), 0x4e4f534a);
  const jsonText = new TextDecoder().decode(bytes.subarray(20, 20 + jsonLen));
  const gltf = JSON.parse(jsonText);
  const binOff = 20 + jsonLen;
  const binLen = view.getUint32(binOff, true);
  assert.equal(view.getUint32(binOff + 4, true), 0x004e4942);
  const bin = bytes.subarray(binOff + 8, binOff + 8 + binLen);
  return { gltf, bin };
}

describe("export_mesh.js serializers", () => {
  it("writes valid binary STL with triangle count and unit normals", () => {
    const quad = makeQuadMesh();
    const bytes = serializeSTL([quad]);
    assert.equal(bytes.byteLength, 84 + 2 * 50);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    assert.equal(view.getUint32(80, true), 2);
    // Normal of (0,0,0)-(10,0,0)-(10,20,0) is (0, 0, 1)
    assert.ok(Math.abs(view.getFloat32(84, true) - 0) < 1e-6);
    assert.ok(Math.abs(view.getFloat32(88, true) - 0) < 1e-6);
    assert.ok(Math.abs(view.getFloat32(92, true) - 1) < 1e-6);
  });

  it("writes valid Wavefront OBJ with 1-based face indices across multiple meshes", () => {
    const m1 = makeQuadMesh();
    const m2 = {
      name: "second.CATPart",
      vertices: new Float32Array([1, 2, 3, 4, 5, 6, 7, 8, 9]),
      triangles: new Uint32Array([0, 1, 2]),
      triColors: null,
    };
    const text = new TextDecoder().decode(serializeOBJ([m1, m2]));
    assert.match(text, /^# CARDIS mesh export/m);
    assert.match(text, /^o quad$/m);
    assert.match(text, /^o second$/m);
    assert.match(text, /^f 1 2 3$/m);
    assert.match(text, /^f 5 6 7$/m);
  });

  it("writes binary PLY with native face colors when enabled and omits them when disabled", () => {
    const quad = makeQuadMesh();
    const withCol = serializePLY([quad], { preserveColors: true });
    const headerWith = new TextDecoder().decode(withCol.subarray(0, 300));
    assert.match(headerWith, /property uchar red/);
    const endIdxWith = headerWith.indexOf("end_header\n") + "end_header\n".length;
    assert.equal(withCol.byteLength - endIdxWith, 4 * 12 + 2 * 16);

    const noCol = serializePLY([quad], { preserveColors: false });
    const headerNo = new TextDecoder().decode(noCol.subarray(0, 300));
    assert.doesNotMatch(headerNo, /property uchar red/);
    const endIdxNo = headerNo.indexOf("end_header\n") + "end_header\n".length;
    assert.equal(noCol.byteLength - endIdxNo, 4 * 12 + 2 * 13);
  });

  it("writes valid glTF 2.0 GLB with POSITION min/max, NORMAL, and optional COLOR_0", () => {
    const quad = makeQuadMesh();
    const glbWith = serializeGLB([quad], { preserveColors: true, modelName: "quad.CATPart" });
    const { gltf: g1 } = parseGLB(glbWith);
    assert.equal(g1.asset.version, "2.0");
    assert.equal(g1.nodes.length, 1);
    assert.equal(g1.meshes.length, 1);
    const prim1 = g1.meshes[0].primitives[0];
    assert.ok("POSITION" in prim1.attributes);
    assert.ok("NORMAL" in prim1.attributes);
    assert.ok("COLOR_0" in prim1.attributes);
    assert.deepEqual(g1.accessors[prim1.attributes.POSITION].min, [0, 0, 0]);
    assert.deepEqual(g1.accessors[prim1.attributes.POSITION].max, [10, 20, 0]);

    const glbNo = serializeGLB([quad], { preserveColors: false, modelName: "quad.CATPart" });
    const { gltf: g2 } = parseGLB(glbNo);
    const prim2 = g2.meshes[0].primitives[0];
    assert.equal("COLOR_0" in prim2.attributes, false);
  });

  it("filters hidden bodies in single-part Visible only scope and reports empty when all hidden", () => {
    const part = {
      name: "two_bodies.CATPart",
      vertices: new Float32Array([
        0, 0, 0, 1, 0, 0, 0, 1, 0,
        10, 0, 0, 11, 0, 0, 10, 1, 0,
      ]),
      triangles: new Uint32Array([0, 1, 2, 3, 4, 5]),
      triColors: new Uint8Array([255, 0, 0, 0, 255, 0]),
      componentLabels: new Int32Array([0, 1]),
    };
    const bodies = [
      { triangles: 1, visible: true },
      { triangles: 1, visible: false },
    ];

    const entire = collectSinglePartExport(part, bodies, "entire");
    assert.equal(entire.totalCount, 2);
    assert.equal(entire.visibleCount, 1);
    assert.equal(entire.triangleCount, 2);

    const visible = collectSinglePartExport(part, bodies, "visible");
    assert.equal(visible.selectedCount, 1);
    assert.equal(visible.triangleCount, 1);
    assert.equal(visible.meshes[0].triangles.length, 3);
    assert.deepEqual(Array.from(visible.meshes[0].triColors), [255, 0, 0]);

    const allHidden = collectSinglePartExport(
      part,
      [{ triangles: 1, visible: false }, { triangles: 1, visible: false }],
      "visible",
    );
    assert.equal(allHidden.selectedCount, 0);
    assert.equal(allHidden.triangleCount, 0);
    assert.equal(allHidden.meshes.length, 0);
  });

  it("applies world/assembly transforms and respects hidden instances in AssemblyScene", () => {
    const asm = new AssemblyScene(null, { applyRootBasis: true });
    const geom = buildBufferGeometry(
      new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]),
      new Uint32Array([0, 1, 2]),
    );
    asm.registerGeometry("Plate", geom, null, null, null, new Uint8Array([10, 20, 30]));
    asm.addInstance({
      instance_name: "Plate.1",
      part_number: "Plate",
      placement_status: STATUS_IDENTITY,
    });
    asm.addInstance({
      instance_name: "Plate.2",
      part_number: "Plate",
      placement_status: STATUS_PLACED,
      transform: [100, 200, 300, 1, 0, 0, 0],
    });
    asm.setInstanceVisibility("Plate.1", false);

    const entire = collectAssemblyExport(asm, "Sub.CATProduct", "entire");
    assert.equal(entire.totalCount, 2);
    assert.equal(entire.visibleCount, 1);
    assert.equal(entire.triangleCount, 2);
    // Second instance translated by (100, 200, 300)
    assert.deepEqual(Array.from(entire.meshes[1].vertices.slice(0, 3)), [100, 200, 300]);

    const vis = collectAssemblyExport(asm, "Sub.CATProduct", "visible");
    assert.equal(vis.selectedCount, 1);
    assert.equal(vis.triangleCount, 1);
    assert.equal(vis.meshes.length, 1);
    assert.equal(vis.meshes[0].name, "Plate.2");
    assert.deepEqual(Array.from(vis.meshes[0].vertices.slice(0, 3)), [100, 200, 300]);

    const { bytes, extension } = serializeExport("glb", vis.meshes, {
      preserveColors: true,
      modelName: "Sub.CATProduct",
    });
    assert.equal(extension, "glb");
    const { gltf } = parseGLB(bytes);
    assert.equal(gltf.nodes.length, 1);
    assert.equal(gltf.nodes[0].name, "Plate.2");
    assert.deepEqual(gltf.accessors[gltf.meshes[0].primitives[0].attributes.POSITION].min, [100, 200, 300]);

    asm.setInstanceVisibility("Plate.2", false);
    const noneVis = collectAssemblyExport(asm, "Sub.CATProduct", "visible");
    assert.equal(noneVis.selectedCount, 0);
    assert.equal(noneVis.triangleCount, 0);
    asm.dispose();
  });
});
