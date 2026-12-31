/**
 * Node.js ES Module Test Suite for Multi-Format Browser Export
 * Covers:
 * - Binary STL serialization (single part, multi-body visible vs entire, transformed assembly)
 * - Wavefront OBJ serialization (named o/g groups per instance, transformed vertices, valid 1-based indices)
 * - Binary glTF 2.0 (.glb) & JSON glTF 2.0 (.gltf) structural validation:
 *   - GLB magic/version/chunk alignment and 4-byte padding
 *   - glTF JSON schema invariants (asset, scenes, nodes, meshes, accessors, bufferViews, buffers)
 *   - Shared geometry deduplication across repeated assembly instances
 *   - Per-instance node names and native CATIA transforms (before exploded-view offsets)
 *   - Native per-triangle CATIA colors (COLOR_0) from triColors and BufferGeometry color attributes
 *   - Exclusion of unresolved and undecodable instances
 *   - Visible-only vs Entire-model filtering (assembly instances and single-part bodiesComponents)
 *   - Zero-visible-triangles error handling
 */

import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import {
  AssemblyScene,
  STATUS_PLACED,
  STATUS_IDENTITY,
  STATUS_UNRESOLVED,
  STATUS_UNDECODABLE,
  buildBufferGeometry,
} from "../site/viewer/assembly_scene.js";
import {
  collectExportScene,
  defaultExportUnitForFormat,
  extractIndexedMeshData,
  resolveExportScale,
  serializeStlBinary,
  serializeObj,
  serializeGltfDocument,
  serializeGlb,
  serializeGltfJson,
  exportSceneToBytes,
} from "../site/viewer/export.js";
import { formatScopeSummary } from "../site/viewer/export_dialog.js";

function makeTriangleGeometry(offsetX = 0, triColors = null) {
  const vertices = new Float32Array([
    offsetX + 0, 0, 0,
    offsetX + 10, 0, 0,
    offsetX + 0, 10, 0,
    offsetX + 10, 10, 0,
  ]);
  const triangles = new Uint32Array([0, 1, 2, 1, 3, 2]);
  return buildBufferGeometry(vertices, triangles, triColors);
}

/**
 * Validates a parsed glTF 2.0 JSON document + binary buffer against core
 * glTF 2.0 structural invariants.
 */
function validateGltf2(gltf, binBuffer) {
  assert.equal(gltf.asset.version, "2.0", "glTF asset.version must be 2.0");
  assert.equal(typeof gltf.scene, "number");
  assert.ok(Array.isArray(gltf.scenes) && gltf.scenes.length >= 1);
  assert.ok(Array.isArray(gltf.nodes) && gltf.nodes.length >= 1);
  assert.ok(Array.isArray(gltf.meshes) && gltf.meshes.length >= 1);
  assert.ok(Array.isArray(gltf.accessors) && gltf.accessors.length >= 2);
  assert.ok(Array.isArray(gltf.bufferViews) && gltf.bufferViews.length >= 2);
  assert.ok(Array.isArray(gltf.buffers) && gltf.buffers.length === 1);
  assert.equal(gltf.buffers[0].byteLength, binBuffer.byteLength, "buffer byteLength must match binary payload");

  for (const bv of gltf.bufferViews) {
    assert.equal(bv.buffer, 0);
    assert.equal(bv.byteOffset % 4, 0, "bufferView byteOffset must be 4-byte aligned");
    assert.ok(bv.byteOffset + bv.byteLength <= binBuffer.byteLength, "bufferView out of bounds");
  }

  for (const acc of gltf.accessors) {
    const bv = gltf.bufferViews[acc.bufferView];
    assert.ok(bv, "accessor must reference valid bufferView");
    assert.ok(acc.count > 0, "accessor count must be positive");
    const compSize = acc.componentType === 5123 ? 2 : 4;
    const elemCount = acc.type === "VEC3" ? 3 : acc.type === "SCALAR" ? 1 : 0;
    assert.ok(elemCount > 0, `unexpected accessor type ${acc.type}`);
    assert.ok((acc.byteOffset || 0) + acc.count * compSize * elemCount <= bv.byteLength);
  }

  for (const mesh of gltf.meshes) {
    assert.ok(Array.isArray(mesh.primitives) && mesh.primitives.length >= 1);
    for (const prim of mesh.primitives) {
      const posAcc = gltf.accessors[prim.attributes.POSITION];
      assert.ok(posAcc, "POSITION accessor required");
      assert.equal(posAcc.type, "VEC3");
      assert.equal(posAcc.componentType, 5126);
      assert.ok(Array.isArray(posAcc.min) && posAcc.min.length === 3, "POSITION min required");
      assert.ok(Array.isArray(posAcc.max) && posAcc.max.length === 3, "POSITION max required");
      for (let i = 0; i < 3; i++) {
        assert.ok(posAcc.min[i] <= posAcc.max[i], "POSITION min <= max");
      }

      if (prim.attributes.COLOR_0 !== undefined) {
        const colAcc = gltf.accessors[prim.attributes.COLOR_0];
        assert.equal(colAcc.type, "VEC3");
        assert.equal(colAcc.count, posAcc.count);
      }

      const idxAcc = gltf.accessors[prim.indices];
      assert.ok(idxAcc, "indices accessor required");
      assert.equal(idxAcc.type, "SCALAR");
      assert.equal(idxAcc.count % 3, 0, "triangle indices must be multiple of 3");
      const bv = gltf.bufferViews[idxAcc.bufferView];
      const dv = new DataView(binBuffer.buffer, binBuffer.byteOffset + bv.byteOffset, bv.byteLength);
      for (let i = 0; i < idxAcc.count; i++) {
        const vi = idxAcc.componentType === 5123 ? dv.getUint16(i * 2, true) : dv.getUint32(i * 4, true);
        assert.ok(vi < posAcc.count, `index ${vi} out of range (${posAcc.count})`);
      }
    }
  }

  for (const node of gltf.nodes) {
    if (node.mesh !== undefined) {
      assert.ok(node.mesh >= 0 && node.mesh < gltf.meshes.length);
    }
    if (node.rotation) {
      assert.equal(node.rotation.length, 4);
      const len = Math.hypot(...node.rotation);
      assert.ok(Math.abs(len - 1) < 1e-4, `quaternion must be unit length, got ${len}`);
    }
  }
}

function parseGlb(glbBytes) {
  const view = new DataView(glbBytes.buffer, glbBytes.byteOffset, glbBytes.byteLength);
  assert.equal(view.getUint32(0, true), 0x46546c67, "GLB magic");
  assert.equal(view.getUint32(4, true), 2, "GLB version 2");
  assert.equal(view.getUint32(8, true), glbBytes.byteLength, "GLB total length");

  const jsonLen = view.getUint32(12, true);
  assert.equal(jsonLen % 4, 0, "JSON chunk 4-byte aligned");
  assert.equal(view.getUint32(16, true), 0x4e4f534a, "JSON chunk type");
  const jsonText = new TextDecoder().decode(glbBytes.subarray(20, 20 + jsonLen));
  const gltf = JSON.parse(jsonText);

  const binStart = 20 + jsonLen;
  const binLen = view.getUint32(binStart, true);
  assert.equal(binLen % 4, 0, "BIN chunk 4-byte aligned");
  assert.equal(view.getUint32(binStart + 4, true), 0x004e4942, "BIN chunk type");
  const binBuffer = glbBytes.subarray(binStart + 8, binStart + 8 + binLen);
  return { gltf, binBuffer };
}

function decodeDataUri(uri) {
  const prefix = "data:application/octet-stream;base64,";
  assert.ok(uri.startsWith(prefix), "glTF buffer URI must be base64 data URI");
  const b64 = uri.slice(prefix.length);
  const raw = atob(b64);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

// --- Test 1: Single part with native triColors in all 4 formats ---
{
  const triColors = new Uint8Array([
    255, 0, 0,   // tri 0: red
    0, 128, 255, // tri 1: blue
  ]);
  const geom = makeTriangleGeometry(0, triColors);
  const meshGroup = new THREE.Group();
  meshGroup.add(new THREE.Mesh(geom, new THREE.MeshStandardMaterial()));

  const scene = collectExportScene({
    mode: "part",
    modelName: "Bracket.CATPart",
    meshObject: meshGroup,
    scope: "entire",
  });
  assert.equal(scene.name, "Bracket");
  assert.equal(scene.triangleCount, 2);
  assert.equal(scene.hasColors, true);
  assert.equal(formatScopeSummary(scene), "2 triangles · entire model");

  // STL
  const stl = exportSceneToBytes(scene, "stl");
  assert.equal(stl.extension, "stl");
  assert.equal(stl.bytes.byteLength, 84 + 2 * 50);
  const stlView = new DataView(stl.bytes.buffer, stl.bytes.byteOffset, stl.bytes.byteLength);
  assert.equal(stlView.getUint32(80, true), 2);

  // OBJ
  const objText = serializeObj(scene);
  assert.match(objText, /^o Bracket$/m);
  assert.match(objText, /^g Bracket$/m);
  const fLines = objText.split("\n").filter((l) => l.startsWith("f "));
  assert.equal(fLines.length, 2);

  // GLB
  const glbBytes = serializeGlb(scene);
  const parsed = parseGlb(glbBytes);
  validateGltf2(parsed.gltf, parsed.binBuffer);
  assert.equal(parsed.gltf.nodes.length, 1);
  assert.equal(parsed.gltf.nodes[0].name, "Bracket");
  assert.ok(parsed.gltf.meshes[0].primitives[0].attributes.COLOR_0 !== undefined, "GLB must preserve COLOR_0");

  // JSON glTF
  const gltfJson = serializeGltfJson(scene);
  const gltfObj = JSON.parse(gltfJson);
  const binFromUri = decodeDataUri(gltfObj.buffers[0].uri);
  validateGltf2(gltfObj, binFromUri);
  assert.ok(gltfObj.meshes[0].primitives[0].attributes.COLOR_0 !== undefined, "glTF must preserve COLOR_0");
}

// --- Test 2: Single part with multiple bodiesComponents (Visible only vs Entire model) ---
{
  // Shared vertex pool with 2 disjoint triangles (Body 1 at X=0..10, Body 2 at X=100..110)
  const positions = new Float32Array([
    0, 0, 0,   10, 0, 0,   0, 10, 0,
    100, 0, 0, 110, 0, 0,  100, 10, 0,
  ]);
  const posAttr = new THREE.BufferAttribute(positions, 3);
  const g0 = new THREE.BufferGeometry();
  g0.setAttribute("position", posAttr);
  g0.setIndex(new THREE.BufferAttribute(new Uint32Array([0, 1, 2]), 1));
  const g1 = new THREE.BufferGeometry();
  g1.setAttribute("position", posAttr);
  g1.setIndex(new THREE.BufferAttribute(new Uint32Array([3, 4, 5]), 1));

  const mat = new THREE.MeshStandardMaterial();
  const bodies = [
    { mesh: new THREE.Mesh(g0, mat), triangles: 1, visible: true },
    { mesh: new THREE.Mesh(g1, mat), triangles: 1, visible: false },
  ];

  const entire = collectExportScene({ mode: "part", modelName: "MultiBody.CATPart", bodiesComponents: bodies, scope: "entire" });
  assert.equal(entire.triangleCount, 2);
  assert.equal(entire.includedCount, 2);
  assert.equal(entire.totalCount, 2);
  assert.equal(formatScopeSummary(entire), "2 triangles · 2 of 2 bodies");

  const visibleOnly = collectExportScene({ mode: "part", modelName: "MultiBody.CATPart", bodiesComponents: bodies, scope: "visible" });
  assert.equal(visibleOnly.triangleCount, 1);
  assert.equal(visibleOnly.includedCount, 1);
  assert.equal(visibleOnly.totalCount, 2);
  assert.equal(formatScopeSummary(visibleOnly), "1 triangle · 1 of 2 bodies");

  // Compacted vertex data for Body 1 must have max.x === 10 (not 110 from hidden Body 2!)
  const glbVisible = parseGlb(serializeGlb(visibleOnly));
  validateGltf2(glbVisible.gltf, glbVisible.binBuffer);
  const posAcc = glbVisible.gltf.accessors[glbVisible.gltf.meshes[0].primitives[0].attributes.POSITION];
  assert.equal(posAcc.count, 3);
  assert.equal(posAcc.max[0], 10);

  // Hiding all bodies yields 0 triangles and throws on export
  bodies[0].visible = false;
  const zeroVisible = collectExportScene({ mode: "part", modelName: "MultiBody.CATPart", bodiesComponents: bodies, scope: "visible" });
  assert.equal(zeroVisible.triangleCount, 0);
  assert.throws(() => exportSceneToBytes(zeroVisible, "stl"), /No triangles to export/);
}

// --- Test 3: Assembly export (hierarchy, transforms, shared geometry, native CATIA pre-explode coords, filtering) ---
{
  const asm = new AssemblyScene(null, { applyRootBasis: true });
  const sharedColors = new Uint8Array([200, 50, 50, 50, 200, 50]);
  const boltGeom = makeTriangleGeometry(0, sharedColors);
  const plateGeom = makeTriangleGeometry(0, null);
  asm.registerGeometry("Bolt_M8", boltGeom);
  asm.registerGeometry("Plate", plateGeom);

  // 2 instances sharing Bolt_M8, 1 instance of Plate, plus 1 unresolved and 1 undecodable
  asm.addInstance({
    instance_name: "Bolt_M8.1",
    part_number: "Bolt_M8",
    placement_status: STATUS_PLACED,
    transform: [50, 0, 0, 1, 0, 0, 0], // translated +50 on X
  });
  asm.addInstance({
    instance_name: "Bolt_M8.2",
    part_number: "Bolt_M8",
    placement_status: STATUS_PLACED,
    transform: [0, 80, 0, 0.70710678, 0, 0, 0.70710678], // translated +80 Y, rotated 90 deg around Z
  });
  asm.addInstance({
    instance_name: "Plate.1",
    part_number: "Plate",
    placement_status: STATUS_IDENTITY,
  });
  asm.addInstance({
    instance_name: "MissingPart.1",
    part_number: "MissingPart",
    placement_status: STATUS_UNRESOLVED,
  });
  asm.addInstance({
    instance_name: "BrokenPlacement.1",
    part_number: "Bolt_M8",
    placement_status: STATUS_UNDECODABLE,
  });

  // Apply exploded-view offset in viewer — export MUST ignore it and use native CATIA coordinates!
  asm.setExplodedScale(2.5);

  // Hide Plate.1
  asm.setInstanceVisibility("Plate.1", false);

  // Scope: Entire model (includes hidden Plate.1, excludes unresolved + undecodable)
  const asmEntire = collectExportScene({
    mode: "assembly",
    modelName: "Gearbox.CATProduct",
    assemblyScene: asm,
    scope: "entire",
  });
  assert.equal(asmEntire.totalCount, 3);
  assert.equal(asmEntire.includedCount, 3);
  assert.equal(asmEntire.triangleCount, 6);
  assert.equal(formatScopeSummary(asmEntire), "6 triangles · 3 of 3 instances");

  // GLB: 3 nodes, but only 2 unique glTF meshes (Bolt_M8.1 and Bolt_M8.2 share mesh 0!)
  const { gltf, binBuffer } = parseGlb(serializeGlb(asmEntire));
  validateGltf2(gltf, binBuffer);
  assert.equal(gltf.nodes.length, 3);
  assert.equal(gltf.meshes.length, 2, "Repeated Bolt_M8 instances must share one glTF mesh");
  assert.deepEqual(gltf.nodes.map((n) => n.name), ["Bolt_M8.1", "Bolt_M8.2", "Plate.1"]);
  assert.equal(gltf.nodes[0].mesh, gltf.nodes[1].mesh, "Bolt_M8.1 and Bolt_M8.2 share mesh index");
  assert.notEqual(gltf.nodes[0].mesh, gltf.nodes[2].mesh);
  // Bolt_M8.1 translation must be exact native [50, 0, 0], NOT exploded!
  assert.ok(Math.abs(gltf.nodes[0].translation[0] - 50) < 1e-5);
  assert.ok(Math.abs(gltf.nodes[0].translation[1]) < 1e-5);
  assert.ok(Math.abs(gltf.nodes[0].translation[2]) < 1e-5);
  // Bolt_M8 mesh must have COLOR_0
  assert.ok(gltf.meshes[gltf.nodes[0].mesh].primitives[0].attributes.COLOR_0 !== undefined);

  // Scope: Visible only (omits hidden Plate.1 -> 2 instances, 4 triangles)
  const asmVisible = collectExportScene({
    mode: "assembly",
    modelName: "Gearbox.CATProduct",
    assemblyScene: asm,
    scope: "visible",
  });
  assert.equal(asmVisible.totalCount, 3);
  assert.equal(asmVisible.includedCount, 2);
  assert.equal(asmVisible.triangleCount, 4);
  assert.equal(formatScopeSummary(asmVisible), "4 triangles · 2 of 3 instances");

  // OBJ: has o/g groups for Bolt_M8.1 and Bolt_M8.2, NOT Plate.1, and applies transform (+50 X)
  const objText = serializeObj(asmVisible);
  assert.match(objText, /^o Bolt_M8\.1$/m);
  assert.match(objText, /^g Bolt_M8\.1$/m);
  assert.match(objText, /^o Bolt_M8\.2$/m);
  assert.doesNotMatch(objText, /Plate\.1/);
  // Vertex (0,0,0) of Bolt_M8.1 transformed by +50 X -> v 50 0 0
  assert.match(objText, /^v 50 0 0$/m);

  // Verify OBJ face indices are all valid 1-based indices within vertex count
  const vCount = objText.split("\n").filter((l) => l.startsWith("v ")).length;
  const fLines = objText.split("\n").filter((l) => l.startsWith("f "));
  assert.equal(fLines.length, 4);
  for (const line of fLines) {
    const tokens = line.split(/\s+/).slice(1);
    assert.equal(tokens.length, 3);
    for (const tok of tokens) {
      const vi = Number(tok.split("/")[0]);
      assert.ok(Number.isInteger(vi) && vi >= 1 && vi <= vCount, `OBJ index ${vi} out of [1..${vCount}]`);
    }
  }

  // STL: 4 triangles, first vertex X must be 50 (native placement, not exploded)
  const stlBytes = serializeStlBinary(asmVisible);
  assert.equal(stlBytes.byteLength, 84 + 4 * 50);
  const dv = new DataView(stlBytes.buffer, stlBytes.byteOffset, stlBytes.byteLength);
  assert.equal(dv.getUint32(80, true), 4);
  // First triangle vertex 0 X sits at byte 84 + 12 (after normal)
  assert.ok(Math.abs(dv.getFloat32(84 + 12, true) - 50) < 1e-4);

  // JSON glTF for visible assembly
  const gltfStr = serializeGltfJson(asmVisible);
  const parsedJson = JSON.parse(gltfStr);
  const decodedBin = decodeDataUri(parsedJson.buffers[0].uri);
  validateGltf2(parsedJson, decodedBin);
  assert.equal(parsedJson.nodes.length, 2);
  assert.equal(parsedJson.meshes.length, 1, "Both visible Bolt_M8 instances share 1 mesh");

  // --- Test 4: Format-aware export unit defaults & scale resolution ---
  assert.equal(defaultExportUnitForFormat("glb"), "m");
  assert.equal(defaultExportUnitForFormat("gltf"), "m");
  assert.equal(defaultExportUnitForFormat("stl"), "mm");
  assert.equal(defaultExportUnitForFormat("obj"), "mm");
  assert.deepEqual(resolveExportScale({ unit: "mm" }), { unit: "mm", scaleFactor: 1 });
  assert.deepEqual(resolveExportScale({ unit: "cm" }), { unit: "cm", scaleFactor: 0.1 });
  assert.deepEqual(resolveExportScale({ unit: "m" }), { unit: "m", scaleFactor: 0.001 });
  const inScale = resolveExportScale({ unit: "in" });
  assert.equal(inScale.unit, "in");
  assert.ok(Math.abs(inScale.scaleFactor - 1 / 25.4) < 1e-12);
  assert.deepEqual(resolveExportScale({ scale: 0.5 }), { unit: "custom", scaleFactor: 0.5 });

  // --- Test 5: Selected-only scope for assembly instance and part body ---
  const asmSelected = collectExportScene({
    mode: "assembly",
    modelName: "Gearbox.CATProduct",
    assemblyScene: asm,
    scope: "selected",
    selectedInstanceId: "Bolt_M8.1",
  });
  assert.equal(asmSelected.includedCount, 1);
  assert.equal(asmSelected.triangleCount, 2);
  assert.equal(asmSelected.items[0].name, "Bolt_M8.1");
  assert.equal(formatScopeSummary(asmSelected), "2 triangles · 1 of 3 instances");

  const asmSelectedNone = collectExportScene({
    mode: "assembly",
    modelName: "Gearbox.CATProduct",
    assemblyScene: asm,
    scope: "selected",
    selectedInstanceId: null,
  });
  assert.equal(asmSelectedNone.includedCount, 0);
  assert.equal(asmSelectedNone.triangleCount, 0);

  const bodyPos = new Float32Array([
    0, 0, 0, 10, 0, 0, 0, 10, 0,
    100, 0, 0, 110, 0, 0, 100, 10, 0,
  ]);
  const bodyPosAttr = new THREE.BufferAttribute(bodyPos, 3);
  const bg0 = new THREE.BufferGeometry();
  bg0.setAttribute("position", bodyPosAttr);
  bg0.setIndex(new THREE.BufferAttribute(new Uint32Array([0, 1, 2]), 1));
  const bg1 = new THREE.BufferGeometry();
  bg1.setAttribute("position", bodyPosAttr);
  bg1.setIndex(new THREE.BufferAttribute(new Uint32Array([3, 4, 5]), 1));
  const bodyMat = new THREE.MeshStandardMaterial();
  const partSelectedBody = collectExportScene({
    mode: "part",
    modelName: "Bracket.CATPart",
    bodiesComponents: [
      { mesh: new THREE.Mesh(bg0, bodyMat), triangles: 1, visible: true },
      { mesh: new THREE.Mesh(bg1, bodyMat), triangles: 1, visible: false },
    ],
    scope: "selected",
    selectedBodyIndex: 1,
  });
  assert.equal(partSelectedBody.includedCount, 1);
  assert.equal(partSelectedBody.triangleCount, 1);
  assert.equal(partSelectedBody.items[0].name, "Component_2");

  // --- Test 6: Scaled exports (STL, OBJ, GLB, glTF) in meters & inches without mutating live geometry ---
  const origPosSnapshot = new Float32Array(boltGeom.getAttribute("position").array);
  const origBoltNodePos = asm.getInstance("Bolt_M8.1").position.clone();

  // Export Bolt_M8.1 (translated +50 mm on X, vertices at 0..10 mm) in meters (scale 0.001)
  const glbMeters = serializeGlb(asmSelected, { unit: "m" });
  const parsedGlbMeters = parseGlb(glbMeters);
  validateGltf2(parsedGlbMeters.gltf, parsedGlbMeters.binBuffer);
  assert.ok(
    Math.abs(parsedGlbMeters.gltf.nodes[0].translation[0] - 0.05) < 1e-6,
    "GLB node translation must be scaled to meters (50 mm -> 0.05 m)",
  );
  const posAcc = parsedGlbMeters.gltf.accessors[0];
  assert.ok(Math.abs(posAcc.max[0] - 0.01) < 1e-6, "GLB accessor max X must be scaled (10 mm -> 0.01 m)");

  const gltfMeters = JSON.parse(serializeGltfJson(asmSelected, { unit: "m" }));
  assert.ok(Math.abs(gltfMeters.nodes[0].translation[0] - 0.05) < 1e-6);

  const stlMeters = serializeStlBinary(asmSelected, { unit: "m" });
  const dvMeters = new DataView(stlMeters.buffer, stlMeters.byteOffset, stlMeters.byteLength);
  assert.ok(Math.abs(dvMeters.getFloat32(84 + 12, true) - 0.05) < 1e-5, "STL vertex X must be 0.05 m");

  const objCm = serializeObj(asmSelected, { unit: "cm" });
  assert.match(objCm, /^v 5 0 0$/m, "OBJ vertex (50, 0, 0) mm must scale to (5, 0, 0) cm");

  // Confirm live Three.js BufferGeometry and Object3D were NOT mutated
  assert.deepEqual(
    Array.from(boltGeom.getAttribute("position").array),
    Array.from(origPosSnapshot),
    "Live BufferGeometry positions must remain untouched after scaled export",
  );
  assert.deepEqual(
    asm.getInstance("Bolt_M8.1").position.toArray(),
    origBoltNodePos.toArray(),
    "Live assembly mesh transform must remain untouched after scaled export",
  );
}

console.log("ALL VIEWER EXPORT TESTS PASSED");
