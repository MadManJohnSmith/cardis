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
  extractIndexedMeshData,
  serializeStlBinary,
  serializeObj,
  serializeGltfDocument,
  serializeGlb,
  serializeGltfJson,
  exportSceneToBytes,
  exportSceneToBytesAsync,
  isExportAbortError,
} from "../site/viewer/export.js";
import { createExportDialog, formatScopeSummary } from "../site/viewer/export_dialog.js";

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
}

// --- Test 4: Cooperative async serialization matches sync bytes, yields, and supports AbortSignal ---
{
  const triColors = new Uint8Array([255, 0, 0, 0, 128, 255]);
  const geom = makeTriangleGeometry(0, triColors);
  const meshGroup = new THREE.Group();
  meshGroup.add(new THREE.Mesh(geom, new THREE.MeshStandardMaterial()));
  const scene = collectExportScene({
    mode: "part",
    modelName: "AsyncPart.CATPart",
    meshObject: meshGroup,
    scope: "entire",
  });

  for (const format of ["stl", "obj", "glb", "gltf"]) {
    let yields = 0;
    const syncOut = exportSceneToBytes(scene, format);
    const asyncOut = await exportSceneToBytesAsync(scene, format, {
      chunkSize: 1,
      yieldIntervalMs: 0,
      yieldControl: async () => {
        yields += 1;
      },
    });
    assert.equal(asyncOut.extension, syncOut.extension);
    assert.equal(asyncOut.mime, syncOut.mime);
    assert.deepEqual(asyncOut.bytes, syncOut.bytes, `async ${format} must match sync bytes`);
    assert.ok(yields >= 1, `async ${format} should yield cooperatively`);
  }

  // Pre-aborted signal throws AbortError immediately
  const preAborted = new AbortController();
  preAborted.abort();
  await assert.rejects(
    () => exportSceneToBytesAsync(scene, "glb", { signal: preAborted.signal }),
    (err) => isExportAbortError(err),
  );

  // Mid-flight abort during yielding throws AbortError
  const midController = new AbortController();
  let midYields = 0;
  await assert.rejects(
    () =>
      exportSceneToBytesAsync(scene, "obj", {
        signal: midController.signal,
        chunkSize: 1,
        yieldIntervalMs: 0,
        yieldControl: async () => {
          midYields += 1;
          if (midYields >= 2) midController.abort();
        },
      }),
    (err) => isExportAbortError(err),
  );
  assert.ok(midYields >= 2, "mid-flight abort should occur after cooperative yields");
}

// --- Test 5: Export dialog native <dialog> lifecycle, error persistence, and mid-export cancel ---
{
  function makeEventTarget() {
    const listeners = new Map();
    return {
      listeners,
      addEventListener(type, fn) {
        if (!listeners.has(type)) listeners.set(type, []);
        listeners.get(type).push(fn);
      },
      dispatch(type, ev = {}) {
        const list = listeners.get(type) || [];
        const eventObj = {
          type,
          target: this,
          defaultPrevented: false,
          preventDefault() {
            this.defaultPrevented = true;
          },
          stopPropagation() {},
          ...ev,
        };
        for (const fn of list) fn(eventObj);
        return eventObj;
      },
    };
  }

  function makeMockControl(extra = {}) {
    const et = makeEventTarget();
    return {
      ...et,
      disabled: false,
      hidden: false,
      textContent: "",
      focused: false,
      focus() {
        this.focused = true;
      },
      ...extra,
    };
  }

  const formatGlb = makeMockControl({ checked: true, value: "glb" });
  const formatStl = makeMockControl({ checked: false, value: "stl" });
  const scopeEntire = makeMockControl({ checked: true, value: "entire" });
  const scopeVisible = makeMockControl({ checked: false, value: "visible" });
  const closeBtn = makeMockControl();
  const cancelBtn = makeMockControl();
  const confirmBtn = makeMockControl();
  const summaryEl = makeMockControl();
  const errorEl = makeMockControl({ hidden: true });
  const statusEl = makeMockControl({ hidden: true });
  const triggerBtn = makeMockControl();

  let showModalCalls = 0;
  let closeCalls = 0;
  const modal = {
    ...makeEventTarget(),
    open: false,
    attrs: {},
    setAttribute(k, v) {
      this.attrs[k] = v;
    },
    showModal() {
      showModalCalls += 1;
      this.open = true;
    },
    close() {
      closeCalls += 1;
      this.open = false;
      this.dispatch("close");
    },
    querySelector(sel) {
      const map = {
        ".export-dialog-card": null,
        "#export-close": closeBtn,
        "#export-cancel": cancelBtn,
        "#export-confirm": confirmBtn,
        "#export-summary": summaryEl,
        "#export-error": errorEl,
        "#export-status": statusEl,
      };
      return map[sel] ?? null;
    },
    querySelectorAll(sel) {
      if (sel === 'input[name="export-format"]') return [formatGlb, formatStl];
      if (sel === 'input[name="export-scope"]') return [scopeEntire, scopeVisible];
      return [];
    },
  };

  const sampleScene = {
    name: "TestBracket",
    mode: "part",
    scope: "entire",
    unitKind: "part",
    items: [],
    totalCount: 1,
    includedCount: 1,
    triangleCount: 12,
    hasColors: false,
  };

  let mode = "throw";
  let releasePendingExport = null;
  const dialog = createExportDialog({
    modal,
    triggerBtn,
    collectScene: (scope) => ({ ...sampleScene, scope }),
    triggerDownload: () => {},
    exportScene: async (_scene, _format, { signal } = {}) => {
      if (mode === "throw") {
        throw new Error("Simulated allocation failure");
      }
      if (mode === "hang") {
        return await new Promise((resolve, reject) => {
          releasePendingExport = resolve;
          if (signal) {
            signal.addEventListener("abort", () => {
              const err = new Error("Export cancelled");
              err.name = "AbortError";
              reject(err);
            });
          }
        });
      }
      return { bytes: new Uint8Array([1, 2, 3]), mime: "model/gltf-binary", extension: "glb" };
    },
  });

  // Open uses native showModal()
  dialog.open(triggerBtn);
  assert.equal(showModalCalls, 1);
  assert.equal(dialog.isOpen(), true);

  // Export failure keeps #export-error visible after paint and across refresh()
  confirmBtn.dispatch("click");
  await new Promise((r) => setTimeout(r, 25));
  assert.equal(errorEl.hidden, false, "export error banner must remain visible");
  assert.match(errorEl.textContent, /Simulated allocation failure/);
  dialog.refresh();
  assert.equal(errorEl.hidden, false, "refresh() must not wipe active export error");

  // Changing format clears the export error
  formatGlb.checked = false;
  formatStl.checked = true;
  formatStl.dispatch("change");
  assert.equal(errorEl.hidden, true, "changing format clears export error");

  // Trigger error again, then verify changing scope clears it
  confirmBtn.dispatch("click");
  await new Promise((r) => setTimeout(r, 25));
  assert.equal(errorEl.hidden, false);
  scopeEntire.checked = false;
  scopeVisible.checked = true;
  scopeVisible.dispatch("change");
  assert.equal(errorEl.hidden, true, "changing scope clears export error");

  // Busy export: native cancel event is prevented, Cancel button aborts cleanly
  mode = "hang";
  confirmBtn.dispatch("click");
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(modal.attrs["aria-busy"], "true");
  assert.equal(cancelBtn.disabled, false, "Cancel must remain enabled while busy");
  const cancelEv = modal.dispatch("cancel");
  assert.equal(cancelEv.defaultPrevented, true, "Escape cancel must be blocked while busy");
  assert.equal(dialog.isOpen(), true);

  cancelBtn.dispatch("click");
  await new Promise((r) => setTimeout(r, 25));
  assert.equal(modal.attrs["aria-busy"], "false", "Cancel button aborts busy export");
  assert.equal(errorEl.hidden, true, "Aborting export does not show an error alert");
  assert.equal(dialog.isOpen(), true, "Dialog stays open after cancelling in-flight export");

  // Closing via native close() restores focus to triggerBtn
  triggerBtn.focused = false;
  dialog.close();
  assert.equal(closeCalls, 1);
  assert.equal(dialog.isOpen(), false);
  assert.equal(triggerBtn.focused, true, "Closing dialog restores focus to trigger");
  assert.ok(releasePendingExport !== null);
}

console.log("ALL VIEWER EXPORT TESTS PASSED");
