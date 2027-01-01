/* Test Suite for 3D Spatial Assembly Placement & Scene Graph (Ticket P3-V4)
   Design Authority: docs/specs/phase6-assembly-viewer-spec.md §5 and §8

   Runs under Node.js 18+ ES module loader.
   Tests:
   1. Coordinate transformation B = R_X(-pi/2) and inverse B^{-1} = R_X(+pi/2)
   2. Matrix composition from 7-tuple [tx, ty, tz, qw, qx, qy, qz]
   3. Basis transformation M_Three = B * M_CATIA * B^{-1}
   4. Geometry pooling and GPU buffer deduplication contract
   5. Exploded view displacement math and non-accumulation
   6. Scene graph hierarchy, AssemblyRoot, and userData tagging
   7. Bounding box, bounding sphere, and camera framing
   8. Visibility toggles and instance isolation
   9. Anti-masking invariant: undecodable placements never defaulted to identity
*/

import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import {
  AssemblyScene,
  GeometryPool,
  STATUS_PLACED,
  STATUS_IDENTITY,
  STATUS_UNRESOLVED,
  STATUS_UNDECODABLE,
  createBasisMatrix,
  createBasisInverseMatrix,
  transformPointBasis,
  composeCatiaMatrix,
  catiaToThreeMatrix,
  composeThreeMatrix,
  decomposeTransform,
  normalizePartNumber,
  buildBufferGeometry,
  buildCurvesGroup,
  computeAssemblyCentroid,
  computeExplodedPosition,
  computeEulerDegrees,
  computeAxisAngle,
  firstVisibleHit,
} from "../site/viewer/assembly_scene.js";

const EPSILON = 1e-6;

function assertClose(a, b, msg = "", tol = EPSILON) {
  assert(
    Math.abs(a - b) <= tol,
    `${msg} expected ${b} but got ${a} (diff ${Math.abs(a - b)} > ${tol})`
  );
}

function assertVector3Close(v, expected, msg = "", tol = EPSILON) {
  assertClose(v.x, expected.x, `${msg} [x]`, tol);
  assertClose(v.y, expected.y, `${msg} [y]`, tol);
  assertClose(v.z, expected.z, `${msg} [z]`, tol);
}

function assertMatrixClose(m1, m2, msg = "", tol = EPSILON) {
  const e1 = m1.elements;
  const e2 = m2.elements;
  for (let i = 0; i < 16; i++) {
    assertClose(e1[i], e2[i], `${msg} element[${i}]`, tol);
  }
}

console.log("Running Assembly Scene Graph & Placement test suite (Ticket P3-V4)...\n");

// --- Test 1: Coordinate Transformation B = R_X(-pi/2) ------------------------

{
  console.log("  Testing Basis Transformation B = R_X(-pi/2)...");

  const B = createBasisMatrix();
  const B_inv = createBasisInverseMatrix();

  // Test B * B^{-1} = Identity
  const identity = new THREE.Matrix4().multiplyMatrices(B, B_inv);
  assertMatrixClose(identity, new THREE.Matrix4().identity(), "B * B^{-1} == I");

  // Test vector mapping: (x, y, z) -> (x, z, -y)
  const p1 = new THREE.Vector3(10, 20, 30);
  const p1_three = transformPointBasis(p1, B);
  assertVector3Close(p1_three, new THREE.Vector3(10, 30, -20), "(10, 20, 30) -> (10, 30, -20)");

  // Inverse mapping: (x, z, -y) -> (x, y, z)
  const p1_recovered = p1_three.clone().applyMatrix4(B_inv);
  assertVector3Close(p1_recovered, p1, "Inverse mapping recovers original vector");

  // Pure axes test:
  // CATIA +X (right) -> Three +X (right)
  const right = transformPointBasis(new THREE.Vector3(1, 0, 0), B);
  assertVector3Close(right, new THREE.Vector3(1, 0, 0), "CATIA +X maps to Three +X");

  // CATIA +Y (forward/in-depth) -> Three -Z (into screen)
  const fwd = transformPointBasis(new THREE.Vector3(0, 1, 0), B);
  assertVector3Close(fwd, new THREE.Vector3(0, 0, -1), "CATIA +Y maps to Three -Z");

  // CATIA +Z (up) -> Three +Y (up)
  const up = transformPointBasis(new THREE.Vector3(0, 0, 1), B);
  assertVector3Close(up, new THREE.Vector3(0, 1, 0), "CATIA +Z maps to Three +Y");

  console.log("  ✓ Basis Transformation B = R_X(-pi/2) and inverse verified");
}

// --- Test 2: Matrix Composition from 7-tuple ----------------------------------

{
  console.log("  Testing Matrix Composition from 7-tuple [tx, ty, tz, qw, qx, qy, qz]...");

  // 1. Identity transform [0, 0, 0, 1, 0, 0, 0]
  const mIdent = composeCatiaMatrix([0, 0, 0, 1, 0, 0, 0]);
  assertMatrixClose(mIdent, new THREE.Matrix4().identity(), "Identity 7-tuple produces identity matrix");

  // 2. Pure translation [15.5, -25.0, 100.2, 1, 0, 0, 0]
  const mTrans = composeCatiaMatrix([15.5, -25.0, 100.2, 1, 0, 0, 0]);
  const pos = new THREE.Vector3();
  mTrans.decompose(pos, new THREE.Quaternion(), new THREE.Vector3());
  assertVector3Close(pos, new THREE.Vector3(15.5, -25.0, 100.2), "Pure translation matches");

  // 3. 90-degree rotation around X axis (CATIA):
  // qw = cos(45 deg) = sqrt(2)/2, qx = sin(45 deg) = sqrt(2)/2, qy = 0, qz = 0
  const s2 = Math.SQRT1_2;
  const mRotX = composeCatiaMatrix([0, 0, 0, s2, s2, 0, 0]);
  // Rotating (0, 1, 0) around X by +90 deg -> (0, 0, 1)
  const vY = new THREE.Vector3(0, 1, 0).applyMatrix4(mRotX);
  assertVector3Close(vY, new THREE.Vector3(0, 0, 1), "90 deg around X maps (0,1,0) -> (0,0,1)");

  // 4. 90-degree rotation around Z axis (CATIA):
  // qw = sqrt(2)/2, qx = 0, qy = 0, qz = sqrt(2)/2
  const mRotZ = composeCatiaMatrix([0, 0, 0, s2, 0, 0, s2]);
  // Rotating (1, 0, 0) around Z by +90 deg -> (0, 1, 0)
  const vX = new THREE.Vector3(1, 0, 0).applyMatrix4(mRotZ);
  assertVector3Close(vX, new THREE.Vector3(0, 1, 0), "90 deg around Z maps (1,0,0) -> (0,1,0)");

  // 5. Combined translation + rotation round-trip
  const original7 = [10.0, 20.0, 30.0, s2, 0, s2, 0]; // 90 deg around Y
  const mCombined = composeCatiaMatrix(original7);
  const decomp = decomposeTransform(mCombined);
  assertClose(decomp[0], 10.0, "round-trip tx");
  assertClose(decomp[1], 20.0, "round-trip ty");
  assertClose(decomp[2], 30.0, "round-trip tz");
  assertClose(Math.abs(decomp[3]), s2, "round-trip qw");
  assertClose(decomp[4], 0.0, "round-trip qx");
  assertClose(Math.abs(decomp[5]), s2, "round-trip qy");
  assertClose(decomp[6], 0.0, "round-trip qz");

  // 6. Non-normalized quaternion guard (e.g. [0, 0, 0, 2, 0, 0, 0])
  const mUnnorm = composeCatiaMatrix([0, 0, 0, 2.0, 0, 0, 0]);
  assertMatrixClose(mUnnorm, new THREE.Matrix4().identity(), "Unnormalized quat is normalized");

  console.log("  ✓ Matrix Composition from 7-tuple verified");
}

// --- Test 3: Coordinate Conversion M_Three = B * M_CATIA * B^{-1} --------------

{
  console.log("  Testing Basis-Converted Matrix M_Three = B * M_CATIA * B^{-1}...");

  const B = createBasisMatrix();
  const B_inv = createBasisInverseMatrix();

  // 1. Pure translation (10, 20, 30) in CATIA:
  // In Three.js coordinates, translation must be (10, 30, -20)
  const mCatiaTrans = composeCatiaMatrix([10, 20, 30, 1, 0, 0, 0]);
  const mThreeTrans = catiaToThreeMatrix(mCatiaTrans, B, B_inv);

  const threePos = new THREE.Vector3();
  mThreeTrans.decompose(threePos, new THREE.Quaternion(), new THREE.Vector3());
  assertVector3Close(threePos, new THREE.Vector3(10, 30, -20), "Translation mapped to (10, 30, -20)");

  // 2. Point equivalence: (M_Three * B * p) == B * (M_CATIA * p)
  // For any point p in CATIA space:
  const testPoints = [
    new THREE.Vector3(0, 0, 0),
    new THREE.Vector3(1, 0, 0),
    new THREE.Vector3(0, 5, 0),
    new THREE.Vector3(-2, 3, 10),
  ];

  const mCatiaComplex = composeCatiaMatrix([15, -10, 25, Math.SQRT1_2, 0, 0, Math.SQRT1_2]);
  const mThreeComplex = catiaToThreeMatrix(mCatiaComplex, B, B_inv);

  for (const p of testPoints) {
    // Left: transform point by M_CATIA in CATIA space, then project to Three via B
    const lhs = p.clone().applyMatrix4(mCatiaComplex).applyMatrix4(B);
    // Right: project point to Three via B, then transform by M_Three
    const rhs = p.clone().applyMatrix4(B).applyMatrix4(mThreeComplex);
    assertVector3Close(lhs, rhs, `Point equivalence for p=(${p.x},${p.y},${p.z})`);
  }

  // 3. Rotation around CATIA Z-axis (up) maps to rotation around Three.js Y-axis (up)
  const angle = Math.PI / 3; // 60 deg
  const qw = Math.cos(angle / 2);
  const qz = Math.sin(angle / 2);
  const mCatiaRotZ = composeCatiaMatrix([0, 0, 0, qw, 0, 0, qz]);
  const mThreeRotY = catiaToThreeMatrix(mCatiaRotZ, B, B_inv);

  const qThree = new THREE.Quaternion();
  mThreeRotY.decompose(new THREE.Vector3(), qThree, new THREE.Vector3());

  // Expected rotation in Three.js around +Y: qy = sin(angle/2), qw = cos(angle/2)
  const qExpected = new THREE.Quaternion(0, Math.sin(angle / 2), 0, Math.cos(angle / 2));
  assertClose(Math.abs(qThree.dot(qExpected)), 1.0, "CATIA Z rotation maps to Three Y rotation");

  console.log("  ✓ Basis-Converted Matrix M_Three = B * M_CATIA * B^{-1} verified");
}

// --- Test 4: Geometry Pooling & GPU Buffer Sharing -----------------------------

{
  console.log("  Testing Geometry Pooling & GPU Buffer Sharing (Contract Verification)...");

  const pool = new GeometryPool();

  // Create two distinct mock geometries (e.g. Bolt and Bracket)
  const geomBolt = buildBufferGeometry(
    new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]),
    new Uint32Array([0, 1, 2])
  );
  const geomBracket = buildBufferGeometry(
    new Float32Array([0, 0, 0, 2, 0, 0, 0, 2, 0]),
    new Uint32Array([0, 1, 2])
  );

  // Register in pool
  pool.set("Bolt_M8", { geometry: geomBolt });
  pool.set("Bracket_L", { geometry: geomBracket });

  // 1. Unique geometry count must equal 2
  assert.equal(pool.size, 2, "Pool size == 2");
  assert.equal(pool.uniqueGeometryCount, 2, "uniqueGeometryCount == 2");

  // 2. Case-insensitive normalization retrieval
  assert(pool.has("Bolt_M8"), "has('Bolt_M8')");
  assert(pool.has("bolt_m8"), "has('bolt_m8') (case-insensitive)");
  assert(pool.has("Bolt_M8.CATPart"), "has('Bolt_M8.CATPart') (extension stripped)");
  assert.equal(pool.get("bolt_m8").geometry, geomBolt, "get('bolt_m8') retrieves geomBolt");

  // 3. Create AssemblyScene with 14 bolts and 4 brackets (18 total instances)
  const assembly = new AssemblyScene(null);
  assembly.registerGeometry("Bolt_M8", geomBolt);
  assembly.registerGeometry("Bracket_L", geomBracket);

  for (let i = 1; i <= 14; i++) {
    assembly.addInstance({
      instance_name: `Bolt_M8.${i}`,
      part_number: "Bolt_M8",
      placement_status: "placed",
      transform: [i * 10, 0, 0, 1, 0, 0, 0],
    });
  }

  for (let j = 1; j <= 4; j++) {
    assembly.addInstance({
      instance_name: `Bracket_L.${j}`,
      part_number: "Bracket_L",
      placement_status: "placed",
      transform: [0, j * 20, 0, 1, 0, 0, 0],
    });
  }

  assert.equal(assembly.totalInstances, 18, "Total instances == 18");
  assert.equal(assembly.uniqueGeometryCount, 2, "Unique geometry allocations == 2 (Proof of memory footprint)");

  // 4. Verify shared BufferGeometry references across all 14 bolts
  const bolt1 = assembly.getInstance("Bolt_M8.1");
  const bolt14 = assembly.getInstance("Bolt_M8.14");
  const meshBolt1 = bolt1.children.find((c) => c.isMesh);
  const meshBolt14 = bolt14.children.find((c) => c.isMesh);

  assert(meshBolt1, "Bolt 1 has mesh");
  assert(meshBolt14, "Bolt 14 has mesh");
  assert.equal(meshBolt1.geometry, geomBolt, "Bolt 1 mesh shares geomBolt");
  assert.equal(meshBolt14.geometry, geomBolt, "Bolt 14 mesh shares geomBolt");
  assert.equal(meshBolt1.geometry, meshBolt14.geometry, "Identical BufferGeometry reference shared between instances");

  // 5. Verify Bracket meshes share geomBracket, distinct from geomBolt
  const bracket1 = assembly.getInstance("Bracket_L.1");
  const meshBracket1 = bracket1.children.find((c) => c.isMesh);
  assert.equal(meshBracket1.geometry, geomBracket, "Bracket 1 shares geomBracket");
  assert.notEqual(meshBolt1.geometry, meshBracket1.geometry, "Bolt and Bracket geometries are distinct");

  // 6. Verify disposal lifecycle
  let disposedGeoms = 0;
  geomBolt.dispose = () => { disposedGeoms++; };
  geomBracket.dispose = () => { disposedGeoms++; };
  assembly.dispose();
  assert.equal(disposedGeoms, 2, "dispose() called on both shared BufferGeometry instances");
  assert.equal(assembly.totalInstances, 0, "Instances cleared on dispose");
  assert.equal(assembly.uniqueGeometryCount, 0, "Geometry pool cleared on dispose");

  console.log("  ✓ Geometry Pooling & GPU Buffer Sharing contract verified");
}

// --- Test 5: Exploded View Displacement Math -----------------------------------

{
  console.log("  Testing Exploded View Displacement Math & Non-Accumulation...");

  const assembly = new AssemblyScene(null);
  const dummyGeom = buildBufferGeometry([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2]);
  assembly.registerGeometry("PartA", dummyGeom);

  // Place 4 instances symmetrically around origin (0, 0, 0)
  // Centroid = (0, 0, 0)
  assembly.addInstance({
    instance_name: "InstEast",
    part_number: "PartA",
    placement_status: "placed",
    transform: [10, 0, 0, 1, 0, 0, 0],
  });
  assembly.addInstance({
    instance_name: "InstWest",
    part_number: "PartA",
    placement_status: "placed",
    transform: [-10, 0, 0, 1, 0, 0, 0],
  });
  assembly.addInstance({
    instance_name: "InstNorth",
    part_number: "PartA",
    placement_status: "placed",
    transform: [0, 20, 0, 1, 0, 0, 0],
  });
  assembly.addInstance({
    instance_name: "InstSouth",
    part_number: "PartA",
    placement_status: "placed",
    transform: [0, -20, 0, 1, 0, 0, 0],
  });

  // Verify aggregate centroid
  assertVector3Close(assembly.assemblyCentroid, new THREE.Vector3(0, 0, 0), "Aggregate centroid == (0,0,0)");

  const instE = assembly.getInstance("InstEast");
  const instN = assembly.getInstance("InstNorth");

  // 1. At scale lambda = 0: positions remain at base positions
  assembly.setExplodedScale(0.0);
  assert.equal(assembly.getExplodedScale(), 0.0);
  let posE = new THREE.Vector3().setFromMatrixPosition(instE.matrix);
  let posN = new THREE.Vector3().setFromMatrixPosition(instN.matrix);
  assertVector3Close(posE, new THREE.Vector3(10, 0, 0), "Scale 0.0: InstEast at (10, 0, 0)");
  assertVector3Close(posN, new THREE.Vector3(0, 20, 0), "Scale 0.0: InstNorth at (0, 20, 0)");

  // 2. At scale lambda = 1.0:
  // d_E = (10, 0, 0) - (0, 0, 0) = (10, 0, 0)
  // pos_E(1.0) = (10, 0, 0) + 1.0 * (10, 0, 0) = (20, 0, 0)
  // d_N = (0, 20, 0) - (0, 0, 0) = (0, 20, 0)
  // pos_N(1.0) = (0, 20, 0) + 1.0 * (0, 20, 0) = (0, 40, 0)
  assembly.setExplodedScale(1.0);
  assert.equal(assembly.getExplodedScale(), 1.0);
  posE.setFromMatrixPosition(instE.matrix);
  posN.setFromMatrixPosition(instN.matrix);
  assertVector3Close(posE, new THREE.Vector3(20, 0, 0), "Scale 1.0: InstEast at (20, 0, 0)");
  assertVector3Close(posN, new THREE.Vector3(0, 40, 0), "Scale 1.0: InstNorth at (0, 40, 0)");

  // 3. At scale lambda = 0.5:
  // pos_E(0.5) = (10, 0, 0) + 0.5 * (10, 0, 0) = (15, 0, 0)
  assembly.setExplodedScale(0.5);
  posE.setFromMatrixPosition(instE.matrix);
  assertVector3Close(posE, new THREE.Vector3(15, 0, 0), "Scale 0.5: InstEast at (15, 0, 0)");

  // 4. Non-accumulation test: slider moved repeatedly 0 -> 2.5 -> 1.0 -> 0.0
  assembly.setExplodedScale(2.5);
  posE.setFromMatrixPosition(instE.matrix);
  assertVector3Close(posE, new THREE.Vector3(35, 0, 0), "Scale 2.5: InstEast at (35, 0, 0)");

  assembly.setExplodedScale(0.0);
  posE.setFromMatrixPosition(instE.matrix);
  assertVector3Close(posE, new THREE.Vector3(10, 0, 0), "Reset scale 0.0 restores exact base position");

  // 5. Rotation preservation:
  // Add rotated instance (90 deg around X) and assert orientation is preserved through explosion
  const s2 = Math.SQRT1_2;
  const instRot = assembly.addInstance({
    instance_name: "InstRot",
    part_number: "PartA",
    placement_status: "placed",
    transform: [5, 5, 5, s2, s2, 0, 0],
  });

  const qInitial = new THREE.Quaternion();
  instRot.matrix.decompose(new THREE.Vector3(), qInitial, new THREE.Vector3());

  assembly.setExplodedScale(1.8);
  const qExploded = new THREE.Quaternion();
  instRot.matrix.decompose(new THREE.Vector3(), qExploded, new THREE.Vector3());

  assertClose(Math.abs(qInitial.dot(qExploded)), 1.0, "Rotation quaternion strictly preserved during explosion");

  console.log("  ✓ Exploded View displacement math and non-accumulation verified");
}

// --- Test 6: Scene Graph Hierarchy, AssemblyRoot & userData --------------------

{
  console.log("  Testing Scene Graph Hierarchy, AssemblyRoot, and userData Tagging...");

  const parentScene = new THREE.Scene();
  const assembly = new AssemblyScene(parentScene);

  // 1. AssemblyRoot node verification
  assert(assembly.root instanceof THREE.Group, "assembly.root is THREE.Group");
  assert.equal(assembly.root.name, "AssemblyRoot", "assembly.root name == 'AssemblyRoot'");
  assert.equal(parentScene.children.includes(assembly.root), true, "AssemblyRoot added to parent Scene");

  // Basis orientation matrix R_X(-pi/2) pinned
  assertMatrixClose(assembly.root.matrix, createBasisMatrix(), "AssemblyRoot has B = R_X(-pi/2) matrix");

  // 2. Add an instance and inspect userData
  const geom = buildBufferGeometry([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2]);
  assembly.registerGeometry("Part001", geom);

  const instNode = assembly.addInstance({
    instance_name: "Part001.1",
    part_number: "Part001",
    placement_status: "placed",
    transform: [10, 20, 30, 1, 0, 0, 0],
    pairing_rule: "triple",
    has_position_attr: true,
  });

  assert(assembly.root.children.includes(instNode), "Instance added to AssemblyRoot children");
  assert.equal(instNode.name, "Part001.1", "Instance node named correctly");

  const ud = instNode.userData;
  assert.equal(ud.instanceName, "Part001.1", "userData.instanceName");
  assert.equal(ud.partNumber, "Part001", "userData.partNumber");
  assert.equal(ud.placementStatus, "placed", "userData.placementStatus");
  assert(ud.originalMatrix instanceof THREE.Matrix4, "userData.originalMatrix is Matrix4");
  assert(ud.currentMatrix instanceof THREE.Matrix4, "userData.currentMatrix is Matrix4");
  assert(ud.catiaMatrix instanceof THREE.Matrix4, "userData.catiaMatrix is Matrix4");
  assert(ud.threeMatrix instanceof THREE.Matrix4, "userData.threeMatrix is Matrix4");
  assert.deepEqual(ud.transform, [10, 20, 30, 1, 0, 0, 0], "userData.transform matches input");

  console.log("  ✓ Scene Graph Hierarchy and userData tagging verified");
}

// --- Test 7: Bounding Box, Bounding Sphere & Camera Framing -------------------

{
  console.log("  Testing Aggregate Bounding Box, Bounding Sphere & Camera Framing...");

  const assembly = new AssemblyScene(null);
  // Triangle with extent [0, 0, 0] to [10, 10, 10]
  const geom = buildBufferGeometry([0, 0, 0, 10, 0, 0, 0, 10, 10], [0, 1, 2]);
  assembly.registerGeometry("BoxPart", geom);

  assembly.addInstance({
    instance_name: "Box.1",
    part_number: "BoxPart",
    placement_status: "placed",
    transform: [0, 0, 0, 1, 0, 0, 0],
  });
  assembly.addInstance({
    instance_name: "Box.2",
    part_number: "BoxPart",
    placement_status: "placed",
    transform: [100, 0, 0, 1, 0, 0, 0],
  });

  // Local CATIA bounding box spans X: [0, 110], Y: [0, 10], Z: [0, 10]
  const catiaBox = assembly.computeBoundingBox("catia");
  assertClose(catiaBox.min.x, 0, "catiaBox min.x");
  assertClose(catiaBox.max.x, 110, "catiaBox max.x");

  // World bounding sphere
  const sphere = assembly.computeBoundingSphere("world");
  assert(Number.isFinite(sphere.radius), "World sphere radius is finite");
  assert(sphere.radius > 50.0, "World sphere radius > 50");

  // Auto-framing mock orbit
  let framedCenter = null;
  let framedRadius = null;
  const mockOrbit = {
    frame(center, radius) {
      framedCenter = center.clone();
      framedRadius = radius;
    },
  };

  assembly.frameCamera(mockOrbit);
  assert(framedCenter !== null, "orbit.frame was invoked");
  assertVector3Close(framedCenter, sphere.center, "framedCenter matches sphere center");
  assertClose(framedRadius, sphere.radius, "framedRadius matches sphere radius");

  console.log("  ✓ Aggregate Bounding Box, Bounding Sphere & Camera Framing verified");
}

// --- Test 8: Visibility & Isolation Controls ----------------------------------

{
  console.log("  Testing Visibility Toggles & Instance Isolation...");

  const assembly = new AssemblyScene(null);
  const geom = buildBufferGeometry([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2]);
  assembly.registerGeometry("P", geom);

  assembly.addInstance({ instance_name: "InstA", part_number: "P", placement_status: "placed", transform: [0, 0, 0, 1, 0, 0, 0] });
  assembly.addInstance({ instance_name: "InstB", part_number: "P", placement_status: "placed", transform: [10, 0, 0, 1, 0, 0, 0] });
  assembly.addInstance({ instance_name: "InstC", part_number: "P", placement_status: "placed", transform: [20, 0, 0, 1, 0, 0, 0] });

  // 1. Toggle visibility of single instance
  assert.equal(assembly.getInstanceVisibility("InstA"), true);
  assembly.setInstanceVisibility("InstA", false);
  assert.equal(assembly.getInstanceVisibility("InstA"), false);
  assembly.toggleInstanceVisibility("InstA");
  assert.equal(assembly.getInstanceVisibility("InstA"), true);

  // 2. Isolate instance
  assembly.isolateInstance("InstB");
  assert.equal(assembly.getInstanceVisibility("InstA"), false, "InstA hidden during isolation");
  assert.equal(assembly.getInstanceVisibility("InstB"), true, "InstB visible during isolation");
  assert.equal(assembly.getInstanceVisibility("InstC"), false, "InstC hidden during isolation");

  // 3. Clear isolation
  assembly.clearIsolation();
  assert.equal(assembly.getInstanceVisibility("InstA"), true, "InstA restored after isolation");
  assert.equal(assembly.getInstanceVisibility("InstB"), true, "InstB restored after isolation");
  assert.equal(assembly.getInstanceVisibility("InstC"), true, "InstC restored after isolation");

  // 4. Toggle isolation on same instance
  assembly.isolateInstance("InstB");
  assert.equal(assembly.getInstanceVisibility("InstA"), false);
  assembly.isolateInstance("InstB"); // Calling again clears isolation
  assert.equal(assembly.getInstanceVisibility("InstA"), true, "Second isolate call toggles/clears isolation");

  console.log("  ✓ Visibility Toggles & Instance Isolation verified");
}

// --- Test 9: Anti-Masking Invariant & 4-State Classification -------------------

{
  console.log("  Testing Anti-Masking Invariant (Clause 3 of P4 Assembly Bar)...");

  const assembly = new AssemblyScene(null);
  const geom = buildBufferGeometry([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2]);
  assembly.registerGeometry("ValidPart", geom);

  // Placed instance
  const instPlaced = assembly.addInstance({
    instance_name: "Valid.1",
    part_number: "ValidPart",
    placement_status: STATUS_PLACED,
    transform: [10, 20, 30, 1, 0, 0, 0],
  });
  assert.equal(instPlaced.userData.placementStatus, STATUS_PLACED);
  assert.equal(instPlaced.visible, true);
  assert.equal(instPlaced.userData.isPlacedSpatial, true);

  // Identity instance
  const instIdent = assembly.addInstance({
    instance_name: "Valid.2",
    part_number: "ValidPart",
    placement_status: STATUS_IDENTITY,
  });
  assert.equal(instIdent.userData.placementStatus, STATUS_IDENTITY);
  assert.equal(instIdent.visible, true);
  assert.equal(instIdent.userData.isPlacedSpatial, true);

  // Unresolved instance (missing CATPart file)
  const instUnres = assembly.addInstance({
    instance_name: "Missing.1",
    part_number: "MissingPart",
    placement_status: STATUS_UNRESOLVED,
  });
  assert.equal(instUnres.userData.placementStatus, STATUS_UNRESOLVED);
  assert.equal(instUnres.visible, false);
  assert.equal(instUnres.userData.isPlacedSpatial, false);

  // Undecodable instance: MUST NEVER be defaulted to origin identity!
  const instUndec = assembly.addInstance({
    instance_name: "Undecodable.1",
    part_number: "ValidPart",
    placement_status: STATUS_UNDECODABLE,
    has_position_attr: true,
  });
  assert.equal(instUndec.userData.placementStatus, STATUS_UNDECODABLE);
  // Anti-masking rule: undecodable instance is NOT rendered as valid spatial instance
  assert.equal(instUndec.visible, false, "Undecodable instance is hidden from 3D scene (never masked)");
  assert.equal(instUndec.userData.isPlacedSpatial, false, "isPlacedSpatial is false");

  // Verify that undecodable instances do NOT contaminate aggregate bounding box or centroid
  const placedList = assembly.getPlacedInstances();
  assert.equal(placedList.length, 2, "Only 2 instances are placed spatial (Valid.1 and Valid.2)");
  assert(!placedList.includes(instUndec), "Undecodable instance excluded from placed instances");

  console.log("  ✓ Anti-Masking Invariant (Clause 3 of P4 Bar) strictly enforced");
}

// --- Test 10: Transform Inspector & Single-Instance Framing -------------------

{
  console.log("  Testing Transform Inspector Details & Single-Instance Framing...");

  const assembly = new AssemblyScene(null);
  const geom = buildBufferGeometry([0, 0, 0, 5, 0, 0, 0, 5, 5], [0, 1, 2]);
  assembly.registerGeometry("PartX", geom);

  // 90 deg around X: qw = sqrt(2)/2, qx = sqrt(2)/2
  const s2 = Math.SQRT1_2;
  assembly.addInstance({
    instance_name: "PartX.1",
    part_number: "PartX",
    placement_status: STATUS_PLACED,
    transform: [12.5, -45.0, 78.2, s2, s2, 0, 0],
    pairing_rule: "bare_pair",
    has_position_attr: true,
  });

  const info = assembly.getInstanceTransformInfo("PartX.1");
  assert(info !== null, "info retrieved");
  assert.equal(info.instanceName, "PartX.1");
  assert.equal(info.partNumber, "PartX");
  assert.equal(info.pairingRule, "bare_pair");
  assert.equal(info.hasPositionAttr, true);
  assertClose(info.translation[0], 12.5);
  assertClose(info.translation[1], -45.0);
  assertClose(info.translation[2], 78.2);

  // Euler angles: 90 deg around X -> x ~ 90, y ~ 0, z ~ 0
  assertClose(info.eulerDeg.x, 90.0, "Euler X degrees");
  assertClose(info.eulerDeg.y, 0.0, "Euler Y degrees");
  assertClose(info.eulerDeg.z, 0.0, "Euler Z degrees");

  // Axis/angle: axis should be [1, 0, 0], angle ~ 90 deg
  assertClose(info.axis[0], 1.0, "Rotation axis X");
  assertClose(info.axis[1], 0.0, "Rotation axis Y");
  assertClose(info.axis[2], 0.0, "Rotation axis Z");
  assertClose(info.angleDeg, 90.0, "Rotation angle degrees");

  // Test frameInstance
  let framedInstCenter = null;
  let framedInstRadius = null;
  const mockOrbit = {
    frame(center, radius) {
      framedInstCenter = center.clone();
      framedInstRadius = radius;
    },
  };

  const sphere = assembly.frameInstance("PartX.1", mockOrbit);
  assert(sphere !== null, "frameInstance returned sphere");
  assert(framedInstCenter !== null, "orbit.frame called");
  assert(framedInstRadius > 0, "framedInstRadius > 0");

  console.log("  ✓ Transform Inspector Details & Single-Instance Framing verified");
}

{
  // #1303.5: the scene hides the instance's group, the child mesh stays visible.
  const root = new THREE.Group();
  const meshAt = (z) => {
    const group = new THREE.Group();
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(2, 2),
      new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }),
    );
    mesh.position.z = z;
    group.add(mesh);
    root.add(group);
    return { group, mesh };
  };
  const front = meshAt(1);
  const back = meshAt(0);
  front.group.visible = false;
  root.updateMatrixWorld(true);
  const ray = new THREE.Raycaster(new THREE.Vector3(0, 0, 5), new THREE.Vector3(0, 0, -1));
  const hits = ray.intersectObject(root, true);
  assert.equal(hits[0].object, front.mesh, "three.js still reports the hidden part");
  assert.equal(firstVisibleHit(hits).object, back.mesh);
  const cutAway = new THREE.Plane(new THREE.Vector3(0, 0, 1), -0.5);
  assert.equal(firstVisibleHit(hits, cutAway), undefined, "the cut side is skipped");
  // Multi-plane array filtering: hit at (0, 0, 0) passes Z plane (z <= 0.5)
  // but fails X plane (x >= 1.0), so the combined array rejects it.
  const passZ = new THREE.Plane(new THREE.Vector3(0, 0, -1), 0.5);
  const rejectX = new THREE.Plane(new THREE.Vector3(1, 0, 0), -1.0);
  const passX = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 1.0);
  assert.equal(firstVisibleHit(hits, [passZ, passX]).object, back.mesh, "hit passing all active planes is kept");
  assert.equal(firstVisibleHit(hits, [passZ, rejectX]), undefined, "hit behind any active plane is skipped");
  assert.equal(firstVisibleHit(hits, []).object, back.mesh, "empty clipping plane list keeps visible hit");
  console.log("  ✓ Picking skips hidden and cut-away parts");
}

// --- Test 11: Lazy Time-Sliced Crease-Edge Generation & Cancellation ----------

{
  console.log("  Testing Lazy Time-Sliced Crease-Edge Generation & Cancellation...");

  const waitForMacrotasks = async (cycles = 4) => {
    for (let i = 0; i < cycles; i += 1) {
      await new Promise((resolve) => setTimeout(resolve, 0));
    }
  };

  // Use a cube geometry so EdgesGeometry(geom, 25) produces non-empty crease edges.
  const makeBoxGeom = (size = 2) => new THREE.BoxGeometry(size, size, size);

  // 1. GeometryPool.set does not eagerly build EdgesGeometry
  const pool = new GeometryPool();
  const boxGeom = makeBoxGeom(2);
  pool.set("BoxPart", { geometry: boxGeom });
  assert.equal(pool.get("BoxPart").edges, null, "GeometryPool.set initializes edges to null");
  pool.dispose();

  // 2. setEdges(false) before loadAssembly skips edge builds completely
  {
    const assembly = new AssemblyScene(null);
    assembly.setEdges(false);

    const geomA = makeBoxGeom(2);
    const catalog = {
      resolvePart: (partNumber) =>
        partNumber === "PartA" ? { getGeometry: async () => ({ geometry: geomA }) } : null,
    };
    const doc = {
      instances: [
        { instance_name: "PartA.1", part_number: "PartA", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
        { instance_name: "PartA.2", part_number: "PartA", placement_status: STATUS_PLACED, transform: [10, 0, 0, 1, 0, 0, 0] },
      ],
    };

    await assembly.loadAssembly(doc, catalog, { autoFrame: false });
    await waitForMacrotasks(4);

    assert.equal(assembly.geometryPool.get("PartA").edges, null, "setEdges(false) skips edge builds");
    for (const inst of assembly.instances.values()) {
      assert.equal(
        inst.children.some((c) => c.name.endsWith("__edges")),
        false,
        `No __edges child attached to ${inst.name} while edges disabled`,
      );
    }

    // 3. setEdges(true) lazily populates shared __edges overlays across repeated instances
    assembly.setEdges(true);
    await waitForMacrotasks(4);

    const poolEntry = assembly.geometryPool.get("PartA");
    assert(poolEntry.edges instanceof THREE.EdgesGeometry, "setEdges(true) lazily builds EdgesGeometry");
    assert(poolEntry.edges.attributes.position.count > 0, "EdgesGeometry has non-empty edge vertices");

    const inst1 = assembly.getInstance("PartA.1");
    const inst2 = assembly.getInstance("PartA.2");
    const edges1 = inst1.children.find((c) => c.name === "PartA.1__edges");
    const edges2 = inst2.children.find((c) => c.name === "PartA.2__edges");
    assert(edges1 instanceof THREE.LineSegments, "PartA.1 has __edges LineSegments");
    assert(edges2 instanceof THREE.LineSegments, "PartA.2 has __edges LineSegments");
    assert.equal(edges1.visible, true, "PartA.1__edges is visible");
    assert.equal(edges2.visible, true, "PartA.2__edges is visible");
    assert.equal(edges1.geometry, poolEntry.edges, "PartA.1 shares pool EdgesGeometry");
    assert.equal(edges2.geometry, poolEntry.edges, "PartA.2 shares pool EdgesGeometry");
    assert.equal(edges1.geometry, edges2.geometry, "Repeated instances share the exact same EdgesGeometry");

    // Verify dispose() disposes the lazily built EdgesGeometry
    let edgesDisposed = 0;
    const origEdgesDispose = poolEntry.edges.dispose.bind(poolEntry.edges);
    poolEntry.edges.dispose = () => {
      edgesDisposed += 1;
      origEdgesDispose();
    };
    assembly.dispose();
    assert.equal(edgesDisposed, 1, "dispose() disposes lazily built EdgesGeometry");
  }

  // 4. clear() cancels pending edge tasks before they run
  {
    const assembly = new AssemblyScene(null, { edgeSliceBudgetMs: 0 });
    const geom1 = makeBoxGeom(1);
    const geom2 = makeBoxGeom(2);
    const catalog = {
      resolvePart: (partNumber) => {
        if (partNumber === "CancelPart1") return { getGeometry: async () => ({ geometry: geom1 }) };
        if (partNumber === "CancelPart2") return { getGeometry: async () => ({ geometry: geom2 }) };
        return null;
      },
    };
    const doc = {
      instances: [
        { instance_name: "CancelPart1.1", part_number: "CancelPart1", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
        { instance_name: "CancelPart2.1", part_number: "CancelPart2", placement_status: STATUS_PLACED, transform: [5, 0, 0, 1, 0, 0, 0] },
      ],
    };

    await assembly.loadAssembly(doc, catalog, { autoFrame: false });
    // Edges are queued on a macrotask timer and have not built yet
    assert.equal(assembly.geometryPool.get("CancelPart1").edges, null, "Edges not built synchronously during loadAssembly");
    assert.equal(assembly.geometryPool.get("CancelPart2").edges, null, "Edges not built synchronously during loadAssembly");

    // Cancel immediately via clear()
    assembly.clear();
    await waitForMacrotasks(4);

    assert.equal(assembly.geometryPool.get("CancelPart1").edges, null, "clear() cancelled pending edge build for CancelPart1");
    assert.equal(assembly.geometryPool.get("CancelPart2").edges, null, "clear() cancelled pending edge build for CancelPart2");
    assembly.dispose();
  }

  // 5. loadAssembly cooperatively yields to macrotasks when exceeding yieldBudgetMs
  {
    const assembly = new AssemblyScene(null);
    assembly.setEdges(false);
    const partCount = 6;
    const catalog = {
      resolvePart: (partNumber) => ({
        getGeometry: async () => ({ geometry: makeBoxGeom(1) }),
      }),
    };
    const doc = {
      instances: Array.from({ length: partCount }, (_, i) => ({
        instance_name: `YieldPart.${i + 1}`,
        part_number: `YieldPart_${i + 1}`,
        placement_status: STATUS_PLACED,
        transform: [i * 3, 0, 0, 1, 0, 0, 0],
      })),
    };

    let macrotaskRanDuringLoad = false;
    setTimeout(() => {
      macrotaskRanDuringLoad = true;
    }, 0);

    await assembly.loadAssembly(doc, catalog, { autoFrame: false, yieldBudgetMs: 0 });
    assert.equal(macrotaskRanDuringLoad, true, "loadAssembly yielded to macrotask queue during load");
    assembly.dispose();
  }

  console.log("  ✓ Lazy Time-Sliced Crease-Edge Generation & Cancellation verified");
}

// --- Test 12: Non-destructive Ghost Others & Safe Show All -------------------

{
  console.log("  Testing Ghost Others (non-destructive material swap) & safe setAllVisibility...");

  const assembly = new AssemblyScene(null);
  const sharedGeom = buildBufferGeometry([0, 0, 0, 4, 0, 0, 0, 4, 0], [0, 1, 2]);
  const sharedMat = new THREE.MeshStandardMaterial({ color: 0x336699, opacity: 1.0, transparent: false });
  assembly.registerGeometry("SharedPart", sharedGeom, null, null, sharedMat);

  const inst1 = assembly.addInstance({
    instance_name: "Shared.1",
    part_number: "SharedPart",
    placement_status: STATUS_PLACED,
    transform: [0, 0, 0, 1, 0, 0, 0],
  });
  const inst2 = assembly.addInstance({
    instance_name: "Shared.2",
    part_number: "SharedPart",
    placement_status: STATUS_PLACED,
    transform: [10, 0, 0, 1, 0, 0, 0],
  });
  const inst3 = assembly.addInstance({
    instance_name: "Shared.3",
    part_number: "SharedPart",
    placement_status: STATUS_IDENTITY,
  });
  const instUnres = assembly.addInstance({
    instance_name: "Missing.1",
    part_number: "NoSuchPart",
    placement_status: STATUS_UNRESOLVED,
  });
  const instUndec = assembly.addInstance({
    instance_name: "BadPose.1",
    part_number: "SharedPart",
    placement_status: STATUS_UNDECODABLE,
  });

  const mesh1 = inst1.getObjectByName("Shared.1__mesh");
  const mesh2 = inst2.getObjectByName("Shared.2__mesh");
  const mesh3 = inst3.getObjectByName("Shared.3__mesh");
  assert.equal(mesh1.material, sharedMat);
  assert.equal(mesh2.material, sharedMat);
  assert.equal(mesh3.material, sharedMat);

  // Ghost others keeping Shared.1 solid
  assert.equal(assembly.ghostOthers("Shared.1", true), "Shared.1");
  assert.equal(assembly.isGhostingActive(), true);
  assert.equal(mesh1.material, sharedMat, "Selected instance keeps original solid material");
  assert.equal(mesh2.material, assembly.ghostMaterial, "Other placed instance uses shared ghost material");
  assert.equal(mesh3.material, assembly.ghostMaterial, "Other identity instance uses shared ghost material");
  assert.equal(sharedMat.transparent, false, "Shared pool material MUST NOT be mutated in place");
  assert.equal(sharedMat.opacity, 1.0, "Shared pool material opacity remains 1.0");
  assert.equal(assembly.ghostMaterial.transparent, true);
  assert.ok(assembly.ghostMaterial.opacity < 0.5, "Ghost material has low opacity");

  // Wireframe sync while ghosted
  assembly.setWireframe(true);
  assert.equal(assembly.ghostMaterial.wireframe, true);
  assert.equal(sharedMat.wireframe, true);
  assembly.setWireframe(false);

  // Toggle ghosting off restores original shared material references
  assert.equal(assembly.ghostOthers("Shared.1", false), null);
  assert.equal(assembly.isGhostingActive(), false);
  assert.equal(mesh1.material, sharedMat);
  assert.equal(mesh2.material, sharedMat, "mesh2 original material restored");
  assert.equal(mesh3.material, sharedMat, "mesh3 original material restored");

  // setAllVisibility(true) + clearIsolation() restores spatial parts and keeps unresolved/undecodable hidden
  assembly.isolateInstance("Shared.1", true);
  assert.equal(inst2.visible, false);
  assembly.setAllVisibility(true);
  assembly.clearIsolation();
  assert.equal(inst1.visible, true);
  assert.equal(inst2.visible, true);
  assert.equal(inst3.visible, true);
  assert.equal(instUnres.visible, false, "Unresolved instance stays hidden on setAllVisibility(true)");
  assert.equal(instUndec.visible, false, "Undecodable instance stays hidden on setAllVisibility(true)");

  assembly.dispose();
  console.log("  ✓ Ghost Others (non-destructive) and safe setAllVisibility verified");
}

// --- Test 13: Stale worldBoundingSphere Reset on Empty Box & clear() ---------

{
  console.log("  Testing worldBoundingSphere reset on empty-box recompute and clear()...");

  const assembly = new AssemblyScene(null);
  assembly.setEdges(false);
  const solidGeom = buildBufferGeometry([0, 0, 0, 10, 0, 0, 0, 10, 10], [0, 1, 2]);
  const emptyGeom = buildBufferGeometry([], []);
  const mockCatalog = {
    resolvePart(partNumber) {
      if (partNumber === "SolidPart") {
        return { async getGeometry() { return { geometry: solidGeom }; } };
      }
      if (partNumber === "EmptyPart") {
        return { async getGeometry() { return { geometry: emptyGeom }; } };
      }
      return null;
    },
  };

  // 1. Load a valid assembly so worldBoundingSphere has non-zero center & radius
  await assembly.loadAssembly(
    {
      instances: [
        {
          instance_name: "Solid.1",
          part_number: "SolidPart",
          placement_status: STATUS_PLACED,
          transform: [100, 0, 0, 1, 0, 0, 0],
        },
      ],
    },
    mockCatalog,
    { autoFrame: false }
  );
  const validSphere = assembly.computeBoundingSphere("world");
  assert(validSphere.radius > 0, "Valid assembly has positive worldBoundingSphere radius");
  assert(validSphere.center.x > 100, "Valid assembly has non-zero worldBoundingSphere center");

  // 2. clear() immediately resets worldBoundingSphere to origin / radius 0
  assembly.clear();
  assertVector3Close(assembly.worldBoundingSphere.center, new THREE.Vector3(0, 0, 0), "clear() resets worldBoundingSphere center");
  assertClose(assembly.worldBoundingSphere.radius, 0, "clear() resets worldBoundingSphere radius to 0");

  // 3. Reload a valid assembly, then load a placed assembly whose geometry is empty
  //    (placed.length > 0 but catiaBoundingBox.isEmpty() === true); sphere must not stay stale.
  await assembly.loadAssembly(
    {
      instances: [
        {
          instance_name: "Solid.1",
          part_number: "SolidPart",
          placement_status: STATUS_PLACED,
          transform: [100, 0, 0, 1, 0, 0, 0],
        },
      ],
    },
    mockCatalog,
    { autoFrame: false }
  );
  await assembly.loadAssembly(
    {
      instances: [
        {
          instance_name: "Empty.1",
          part_number: "EmptyPart",
          placement_status: STATUS_PLACED,
          transform: [0, 0, 0, 1, 0, 0, 0],
        },
      ],
    },
    mockCatalog,
    { autoFrame: false }
  );

  assert.equal(assembly.getPlacedInstances().length, 1, "Empty-mesh instance is still placed");
  assert.equal(assembly.computeBoundingBox("world").isEmpty(), true, "Empty-mesh assembly world box is empty");
  const emptySphere = assembly.computeBoundingSphere("world");
  assertVector3Close(emptySphere.center, new THREE.Vector3(0, 0, 0), "Empty-box recompute resets worldBoundingSphere center");
  assertClose(emptySphere.radius, 0, "Empty-box recompute resets worldBoundingSphere radius to 0");

  // 4. Even without clear(), _recomputeBoundsAndCentroid() resets a non-zero sphere when catiaBoundingBox is empty
  assembly.worldBoundingSphere.set(new THREE.Vector3(50, 50, 50), 25);
  const recomputedSphere = assembly.computeBoundingSphere("world");
  assertVector3Close(recomputedSphere.center, new THREE.Vector3(0, 0, 0), "Recompute without clear() resets center");
  assertClose(recomputedSphere.radius, 0, "Recompute without clear() resets radius to 0");
  assembly.dispose();

  console.log("  ✓ Stale worldBoundingSphere reset verified");
}

// --- Test 14: Cached Visible Pickable Meshes & Non-Recursive Raycast Parity --

{
  console.log("  Testing getPickableMeshes() cache, overlay exclusion, and raycast parity...");

  const assembly = new AssemblyScene(null, { edgeSliceBudgetMs: 100 });
  const boxGeomA = new THREE.BoxGeometry(10, 10, 10);
  const boxGeomB = new THREE.BoxGeometry(10, 10, 10);
  const curvesGroup = buildCurvesGroup([new Float32Array([0, 0, 0, 10, 0, 0])]);

  // Register geometries (including edges and curves overlays)
  assembly.registerGeometry("PartA", boxGeomA, curvesGroup);
  assembly.registerGeometry("PartB", boxGeomB, null);
  assembly.geometryPool.get("PartA").edges = new THREE.EdgesGeometry(boxGeomA, 25);
  assembly.geometryPool.get("PartB").edges = new THREE.EdgesGeometry(boxGeomB, 25);

  assert.deepEqual(assembly.getPickableMeshes(), [], "Empty assembly has no pickable meshes");

  // Add two placed instances along CATIA +X, plus unresolved, undecodable, and geometry-less instances
  const instA = assembly.addInstance({
    instance_name: "PartA.1",
    part_number: "PartA",
    placement_status: STATUS_PLACED,
    transform: [0, 0, 0, 1, 0, 0, 0],
  });
  const instB = assembly.addInstance({
    instance_name: "PartB.1",
    part_number: "PartB",
    placement_status: STATUS_PLACED,
    transform: [0, 0, 20, 1, 0, 0, 0],
  });
  assembly.addInstance({
    instance_name: "PartUnres.1",
    part_number: "PartA",
    placement_status: STATUS_UNRESOLVED,
    transform: null,
  });
  assembly.addInstance({
    instance_name: "PartUndec.1",
    part_number: "PartA",
    placement_status: STATUS_UNDECODABLE,
    transform: null,
  });
  assembly.addInstance({
    instance_name: "PartNoGeom.1",
    part_number: "MissingPart",
    placement_status: STATUS_PLACED,
    transform: [50, 0, 0, 1, 0, 0, 0],
  });

  // Verify __edges and __curves children exist on instA but are excluded from getPickableMeshes()
  assert(instA.children.some((c) => c.name === "PartA.1__edges"), "instA has __edges LineSegments");
  assert(instA.children.some((c) => c.name === "PartA.1__curves"), "instA has __curves overlay");

  const initialPickable = assembly.getPickableMeshes();
  assert.deepEqual(
    initialPickable.map((m) => m.name),
    ["PartA.1__mesh", "PartB.1__mesh"],
    "getPickableMeshes returns only visible placed instance meshes"
  );
  assert(initialPickable.every((m) => m.isMesh), "All pickable items are THREE.Mesh");
  assert.equal(
    assembly.getPickableMeshes(),
    initialPickable,
    "Repeated getPickableMeshes() returns cached array reference when clean"
  );

  // Hidden root returns empty array without losing cache when restored
  assembly.root.visible = false;
  assert.deepEqual(assembly.getPickableMeshes(), [], "Hidden root returns []");
  assembly.root.visible = true;
  assert.deepEqual(
    assembly.getPickableMeshes().map((m) => m.name),
    ["PartA.1__mesh", "PartB.1__mesh"],
    "Restoring root.visible restores pickable meshes"
  );

  // Helper to compare non-recursive cached raycast vs recursive scene.root raycast
  assembly.root.updateMatrixWorld(true);
  const raycaster = new THREE.Raycaster();
  // Ray from above in Three.js Y-up space shooting down (-Y) through both boxes at (0, 20, 0) and (0, 0, 0)
  // (CATIA Z=+20 maps to Three.js Y=+20)
  raycaster.set(new THREE.Vector3(0, 50, 0), new THREE.Vector3(0, -1, 0));

  function assertRaycastParity(label, clipPlanes = null) {
    const recursiveHit = firstVisibleHit(
      raycaster.intersectObject(assembly.root, true),
      clipPlanes
    );
    const cachedHit = firstVisibleHit(
      raycaster.intersectObjects(assembly.getPickableMeshes(), false),
      clipPlanes
    );
    if (!recursiveHit) {
      assert.equal(cachedHit, undefined, `${label}: both should miss`);
    } else {
      assert(cachedHit, `${label}: cached raycast should hit`);
      assert.equal(cachedHit.object, recursiveHit.object, `${label}: hit mesh matches`);
      assertClose(cachedHit.distance, recursiveHit.distance, `${label}: hit distance matches`, 1e-5);
      assertVector3Close(cachedHit.point, recursiveHit.point, `${label}: hit point matches`, 1e-5);
    }
    return cachedHit;
  }

  // All visible: hits upper box PartB.1 first
  const hitAll = assertRaycastParity("all visible");
  assert.equal(hitAll.object.name, "PartB.1__mesh", "All visible hits PartB.1 first");

  // With section clipping plane cutting off Y > 10 (keeps Y <= 10): hits PartA.1
  const clipPlane = new THREE.Plane(new THREE.Vector3(0, -1, 0), 10);
  const hitClipped = assertRaycastParity("section clipped", [clipPlane]);
  assert.equal(hitClipped.object.name, "PartA.1__mesh", "Clipped raycast hits PartA.1");

  // setInstanceVisibility hides PartB.1 -> hits PartA.1
  assembly.setInstanceVisibility("PartB.1", false);
  assert.deepEqual(
    assembly.getPickableMeshes().map((m) => m.name),
    ["PartA.1__mesh"],
    "setInstanceVisibility(false) removes hidden mesh"
  );
  const hitAfterHide = assertRaycastParity("after setInstanceVisibility(PartB.1, false)");
  assert.equal(hitAfterHide.object.name, "PartA.1__mesh");

  // toggleInstanceVisibility restores PartB.1
  assembly.toggleInstanceVisibility("PartB.1");
  assert.deepEqual(
    assembly.getPickableMeshes().map((m) => m.name),
    ["PartA.1__mesh", "PartB.1__mesh"],
    "toggleInstanceVisibility restores mesh"
  );
  assertRaycastParity("after toggleInstanceVisibility(PartB.1)");

  // isolateInstance keeps only PartA.1
  assembly.isolateInstance("PartA.1", true);
  assert.deepEqual(
    assembly.getPickableMeshes().map((m) => m.name),
    ["PartA.1__mesh"],
    "isolateInstance keeps only isolated mesh"
  );
  const hitIsolated = assertRaycastParity("isolated PartA.1");
  assert.equal(hitIsolated.object.name, "PartA.1__mesh");

  // clearIsolation restores both spatial instances (still excluding unresolved/undecodable)
  assembly.clearIsolation();
  assert.deepEqual(
    assembly.getPickableMeshes().map((m) => m.name),
    ["PartA.1__mesh", "PartB.1__mesh"],
    "clearIsolation restores spatial meshes"
  );
  assertRaycastParity("after clearIsolation");

  // setAllVisibility(false) empties pickable meshes; setAllVisibility(true) restores spatial meshes
  assembly.setAllVisibility(false);
  assert.deepEqual(assembly.getPickableMeshes(), [], "setAllVisibility(false) empties pickable meshes");
  assertRaycastParity("after setAllVisibility(false)");

  assembly.setAllVisibility(true);
  assert.deepEqual(
    assembly.getPickableMeshes().map((m) => m.name),
    ["PartA.1__mesh", "PartB.1__mesh"],
    "setAllVisibility(true) restores spatial meshes only"
  );
  assertRaycastParity("after setAllVisibility(true)");

  // clear() and dispose() empty pickable meshes
  assembly.clear();
  assert.deepEqual(assembly.getPickableMeshes(), [], "clear() empties pickable meshes");
  assembly.dispose();
  assert.deepEqual(assembly.getPickableMeshes(), [], "dispose() empties pickable meshes");

  console.log("  ✓ getPickableMeshes() cache, overlay exclusion, and raycast parity verified");
}

// --- Test 15: Stale-Generation Decode Failures & Decode Parity ---------------

{
  console.log("  Testing stale-generation decode failures and loadAssembly/resolveIncrementalParts parity...");

  const origWarn = console.warn;
  const warnCalls = [];
  console.warn = (...args) => {
    warnCalls.push(args);
  };

  try {
    // 1. Stale-generation decode failure in loadAssembly via getGeometry() catch path
    {
      const assembly = new AssemblyScene(null);
      assembly.setEdges(false);
      warnCalls.length = 0;

      let rejectGeom;
      const catalog = {
        resolvePart: (partNumber) =>
          partNumber === "SlowGeom"
            ? {
                getGeometry: () =>
                  new Promise((_, reject) => {
                    rejectGeom = reject;
                  }),
              }
            : null,
      };
      const doc = {
        instances: [
          {
            instance_name: "SlowGeom.1",
            part_number: "SlowGeom",
            placement_status: STATUS_PLACED,
            transform: [0, 0, 0, 1, 0, 0, 0],
          },
        ],
      };

      const loadPromise = assembly.loadAssembly(doc, catalog, { autoFrame: false });
      await new Promise((r) => setTimeout(r, 0));

      // Supersede the in-flight load before getGeometry() rejects
      assembly.clear();
      rejectGeom(new Error("stale predecoded failure"));

      const counts = await loadPromise;
      assert.equal(counts.cancelled, undefined, "Stale generation exit should return snapshot counts, not cancelled");
      assert.equal(counts.totalInstances, 0, "Stale load must not instantiate failed part");
      assert.equal(counts.undecodableInstances, 0, "Stale load must not record undecodable instances");
      assert.equal(assembly.instances.size, 0, "Scene instances remain empty after stale getGeometry rejection");
      assert.equal(assembly.geometryPool.uniqueGeometryCount, 0, "GeometryPool remains untouched");
      assert.equal(warnCalls.length, 0, "Stale getGeometry rejection must not log console.warn");
      assembly.dispose();
    }

    // 2. Stale-generation decode failure in loadAssembly via getBytes() catch path
    {
      const assembly = new AssemblyScene(null);
      assembly.setEdges(false);
      warnCalls.length = 0;

      let rejectBytes;
      const catalog = {
        resolvePart: (partNumber) =>
          partNumber === "SlowBytes"
            ? {
                getBytes: () =>
                  new Promise((_, reject) => {
                    rejectBytes = reject;
                  }),
              }
            : null,
      };
      const doc = {
        instances: [
          {
            instance_name: "SlowBytes.1",
            part_number: "SlowBytes",
            placement_status: STATUS_PLACED,
            transform: [0, 0, 0, 1, 0, 0, 0],
          },
        ],
      };

      const loadPromise = assembly.loadAssembly(doc, catalog, {
        autoFrame: false,
        decodeExport: () => {
          throw new Error("should not be called");
        },
      });
      await new Promise((r) => setTimeout(r, 0));

      // Supersede the in-flight load before getBytes() rejects
      assembly.clear();
      rejectBytes({ error_class: "io-error", detail: "aborted read" });

      const counts = await loadPromise;
      assert.equal(counts.cancelled, undefined, "Stale generation exit should return snapshot counts, not cancelled");
      assert.equal(counts.totalInstances, 0, "Stale load must not instantiate failed part");
      assert.equal(counts.undecodableInstances, 0, "Stale load must not record undecodable instances");
      assert.equal(assembly.instances.size, 0, "Scene instances remain empty after stale getBytes rejection");
      assert.equal(assembly.geometryPool.uniqueGeometryCount, 0, "GeometryPool remains untouched");
      assert.equal(warnCalls.length, 0, "Stale getBytes rejection must not log console.warn");
      assembly.dispose();
    }

    // 3. Stale-generation and cancellation disposal of decoded.geometry after getGeometry() resolves
    for (const mode of ["cancelled", "stale"]) {
      const assembly = new AssemblyScene(null);
      assembly.setEdges(false);
      let resolveGeom;
      let cancelled = false;
      let disposedCount = 0;

      const geom = buildBufferGeometry([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2]);
      const origDispose = geom.dispose.bind(geom);
      geom.dispose = () => {
        disposedCount += 1;
        origDispose();
      };

      const catalog = {
        resolvePart: () => ({
          getGeometry: () =>
            new Promise((resolve) => {
              resolveGeom = resolve;
            }),
        }),
      };
      const doc = {
        instances: [
          {
            instance_name: "LateGeom.1",
            part_number: "LateGeom",
            placement_status: STATUS_PLACED,
            transform: [0, 0, 0, 1, 0, 0, 0],
          },
        ],
      };

      const loadPromise = assembly.loadAssembly(doc, catalog, {
        autoFrame: false,
        isCancelled: () => cancelled,
      });
      await new Promise((r) => setTimeout(r, 0));

      if (mode === "cancelled") {
        cancelled = true;
      } else {
        assembly.clear();
      }
      resolveGeom({ geometry: geom });

      const counts = await loadPromise;
      assert.equal(disposedCount, 1, `decoded.geometry must be disposed on ${mode} getGeometry resolution`);
      assert.equal(assembly.geometryPool.has("LateGeom"), false, `GeometryPool must not register ${mode} geometry`);
      assert.equal(counts.cancelled, mode === "cancelled" ? true : undefined);
      assembly.dispose();
    }

    // 4. Decode error formatting, classificationDetail, and summary || null parity
    //    between loadAssembly and resolveIncrementalParts
    {
      const errorCases = [
        {
          part: "ErrClassDetail",
          err: { error_class: "corrupt-part", detail: "truncated B-Rep stream" },
          existingDetail: "placement warning",
          expectedDetail: "placement warning; part decode failed: corrupt-part: truncated B-Rep stream",
        },
        {
          part: "ErrDetailOnly",
          err: { detail: "empty tessellation" },
          existingDetail: null,
          expectedDetail: "part decode failed: empty tessellation",
        },
        {
          part: "ErrMessage",
          err: new Error("invalid magic bytes"),
          existingDetail: null,
          expectedDetail: "part decode failed: invalid magic bytes",
        },
        {
          part: "ErrString",
          err: "raw failure string",
          existingDetail: null,
          expectedDetail: "part decode failed: raw failure string",
        },
        {
          part: "ErrNull",
          err: null,
          existingDetail: null,
          expectedDetail: "part decode failed: unknown decode error",
        },
      ];

      const doc = {
        instances: [
          {
            instance_name: "ValidNoSummary.1",
            part_number: "ValidNoSummary",
            placement_status: STATUS_PLACED,
            transform: [0, 0, 0, 1, 0, 0, 0],
          },
          ...errorCases.map((tc, i) => ({
            instance_name: `${tc.part}.1`,
            part_number: tc.part,
            placement_status: STATUS_PLACED,
            classification_detail: tc.existingDetail,
            transform: [(i + 1) * 10, 0, 0, 1, 0, 0, 0],
          })),
        ],
      };

      const errByPart = new Map(errorCases.map((tc) => [tc.part, tc.err]));
      const makeCatalog = () => ({
        resolvePart: (partNumber) => ({
          getBytes: async () => new TextEncoder().encode(partNumber),
        }),
      });
      const decodeExport = (bytes) => {
        const pn = new TextDecoder().decode(bytes);
        if (errByPart.has(pn)) {
          throw errByPart.get(pn);
        }
        return {
          vertices: new Float32Array([0, 0, 0, 5, 0, 0, 0, 5, 0]),
          triangles: new Uint32Array([0, 1, 2]),
          // Intentionally omit `summary` to verify normalization to `null`
        };
      };

      // Full load path
      const fullScene = new AssemblyScene(null);
      fullScene.setEdges(false);
      const fullCounts = await fullScene.loadAssembly(doc, makeCatalog(), {
        autoFrame: false,
        decodeExport,
      });

      // Incremental path: start with empty catalog, then resolve all parts incrementally
      const incScene = new AssemblyScene(null);
      incScene.setEdges(false);
      await incScene.loadAssembly(doc, null, { autoFrame: false });
      const incCounts = await incScene.resolveIncrementalParts(doc, makeCatalog(), {
        decodeExport,
      });

      assert.equal(fullCounts.placedInstances, 1);
      assert.equal(incCounts.placedInstances, 1);
      assert.equal(fullCounts.undecodableInstances, errorCases.length);
      assert.equal(incCounts.undecodableInstances, errorCases.length);
      assert.strictEqual(
        fullScene.geometryPool.get("ValidNoSummary").summary,
        null,
        "loadAssembly normalizes missing decoded.summary to null",
      );
      assert.strictEqual(
        incScene.geometryPool.get("ValidNoSummary").summary,
        null,
        "resolveIncrementalParts normalizes missing decoded.summary to null",
      );

      for (const tc of errorCases) {
        const fullInst = fullScene.getInstance(`${tc.part}.1`);
        const incInst = incScene.getInstance(`${tc.part}.1`);
        assert.equal(fullInst.userData.placementStatus, STATUS_UNDECODABLE, `loadAssembly marks ${tc.part} undecodable`);
        assert.equal(incInst.userData.placementStatus, STATUS_UNDECODABLE, `resolveIncrementalParts marks ${tc.part} undecodable`);
        assert.equal(
          fullInst.userData.classificationDetail,
          tc.expectedDetail,
          `loadAssembly formats decode error for ${tc.part}`,
        );
        assert.equal(
          incInst.userData.classificationDetail,
          tc.expectedDetail,
          `resolveIncrementalParts formats decode error for ${tc.part}`,
        );
      }

      fullScene.dispose();
      incScene.dispose();
    }
  } finally {
    console.warn = origWarn;
  }

  console.log("  ✓ Stale-generation decode failures & loadAssembly/resolveIncrementalParts parity verified");
}

// --- Test 16: computeInstanceBoundingBox (CATIA, World, Exploded, Missing) ---

{
  console.log("  Testing computeInstanceBoundingBox (catia/world/exploded/missing)...");

  const assembly = new AssemblyScene(null, { applyRootBasis: true });
  assembly.setEdges(false);

  // Unit box centered at origin: [-1, 1] x [-2, 2] x [-3, 3]
  const boxGeom = new THREE.BoxGeometry(2, 4, 6);
  assembly.registerGeometry("BlockPart", boxGeom);

  assembly.addInstance({
    instance_name: "Block.1",
    part_number: "BlockPart",
    placement_status: STATUS_PLACED,
    transform: [10, 20, 30, 1, 0, 0, 0],
  });
  assembly.addInstance({
    instance_name: "Block.2",
    part_number: "BlockPart",
    placement_status: STATUS_PLACED,
    transform: [30, 20, 30, 1, 0, 0, 0],
  });
  assembly.addInstance({
    instance_name: "Missing.1",
    part_number: "NoSuchPart",
    placement_status: STATUS_UNRESOLVED,
  });

  // 1. CATIA space bounds for Block.1: [9, 11] x [18, 22] x [27, 33]
  const catiaBox = assembly.computeInstanceBoundingBox("Block.1", "catia");
  assert.equal(catiaBox.isEmpty(), false, "Block.1 CATIA box is non-empty");
  assertVector3Close(catiaBox.min, new THREE.Vector3(9, 18, 27), "Block.1 CATIA min");
  assertVector3Close(catiaBox.max, new THREE.Vector3(11, 22, 33), "Block.1 CATIA max");

  // 2. World space bounds (R_X(-pi/2): (x, y, z) -> (x, z, -y))
  //    x: [9, 11], y_world = z_catia: [27, 33], z_world = -y_catia: [-22, -18]
  const worldBox = assembly.computeInstanceBoundingBox("Block.1", "world");
  assert.equal(worldBox.isEmpty(), false, "Block.1 world box is non-empty");
  assertVector3Close(worldBox.min, new THREE.Vector3(9, 27, -22), "Block.1 world min");
  assertVector3Close(worldBox.max, new THREE.Vector3(11, 33, -18), "Block.1 world max");

  // Default space parameter is "world"
  const defaultWorldBox = assembly.computeInstanceBoundingBox("Block.1");
  assertVector3Close(defaultWorldBox.min, worldBox.min, "Default space matches world min");
  assertVector3Close(defaultWorldBox.max, worldBox.max, "Default space matches world max");

  // Consistent with frameInstance bounding sphere
  const framedSphere = assembly.frameInstance("Block.1", null, null);
  const expectedSphere = worldBox.getBoundingSphere(new THREE.Sphere());
  assert(framedSphere !== null, "frameInstance returns sphere for Block.1");
  assertVector3Close(framedSphere.center, expectedSphere.center, "frameInstance center matches world box");
  assertClose(framedSphere.radius, expectedSphere.radius, "frameInstance radius matches world box");

  // 3. Exploded view shifts instance bounds accordingly
  //    Base positions: Block.1 at (10,20,30), Block.2 at (30,20,30) -> centroid (20,20,30)
  //    At lambda=1.0: Block.1 moves to (0, 20, 30) -> CATIA X is [-1, 1]
  assembly._recomputeBoundsAndCentroid();
  assembly.setExplodedScale(1.0);
  const explodedCatiaBox = assembly.computeInstanceBoundingBox("Block.1", "catia");
  assertVector3Close(explodedCatiaBox.min, new THREE.Vector3(-1, 18, 27), "Exploded CATIA min");
  assertVector3Close(explodedCatiaBox.max, new THREE.Vector3(1, 22, 33), "Exploded CATIA max");

  const explodedWorldBox = assembly.computeInstanceBoundingBox("Block.1", "world");
  assertVector3Close(explodedWorldBox.min, new THREE.Vector3(-1, 27, -22), "Exploded world min");
  assertVector3Close(explodedWorldBox.max, new THREE.Vector3(1, 33, -18), "Exploded world max");

  // 4. Missing and unresolved instance IDs return empty Box3
  assert.equal(assembly.computeInstanceBoundingBox("DoesNotExist", "catia").isEmpty(), true, "Missing ID returns empty CATIA box");
  assert.equal(assembly.computeInstanceBoundingBox("DoesNotExist", "world").isEmpty(), true, "Missing ID returns empty world box");
  assert.equal(assembly.computeInstanceBoundingBox("Missing.1", "catia").isEmpty(), true, "Unresolved instance returns empty CATIA box");
  assert.equal(assembly.computeInstanceBoundingBox("Missing.1", "world").isEmpty(), true, "Unresolved instance returns empty world box");

  assembly.dispose();
  console.log("  ✓ computeInstanceBoundingBox (CATIA, world, exploded, missing) verified");
}

// --- Test 17: Cached Geometry Index & O(1) Edge Queue Cursor -----------------

{
  console.log("  Testing Cached Geometry Index & O(1) Edge Queue Cursor...");

  const waitForMacrotasks = async (cycles = 4) => {
    for (let i = 0; i < cycles; i += 1) {
      await new Promise((resolve) => setTimeout(resolve, 0));
    }
  };

  const makeBoxGeom = (size = 2) => new THREE.BoxGeometry(size, size, size);

  // 1. Multi-slice edge build advances cursor and resets queue/cursor on drain
  {
    let updateCallbacks = 0;
    const assembly = new AssemblyScene(null, {
      edgeSliceBudgetMs: 0,
      onEdgesUpdated: () => {
        updateCallbacks += 1;
      },
    });

    const geoms = [makeBoxGeom(1), makeBoxGeom(2), makeBoxGeom(3), makeBoxGeom(4)];
    const catalog = {
      resolvePart: (partNumber) => {
        const idx = Number(partNumber.replace("SlicePart", "")) - 1;
        return geoms[idx] ? { getGeometry: async () => ({ geometry: geoms[idx] }) } : null;
      },
    };
    const doc = {
      instances: [
        { instance_name: "SlicePart1.1", part_number: "SlicePart1", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
        { instance_name: "SlicePart1.2", part_number: "SlicePart1", placement_status: STATUS_PLACED, transform: [5, 0, 0, 1, 0, 0, 0] },
        { instance_name: "SlicePart2.1", part_number: "SlicePart2", placement_status: STATUS_PLACED, transform: [10, 0, 0, 1, 0, 0, 0] },
        { instance_name: "SlicePart2.2", part_number: "SlicePart2", placement_status: STATUS_PLACED, transform: [15, 0, 0, 1, 0, 0, 0] },
        { instance_name: "SlicePart3.1", part_number: "SlicePart3", placement_status: STATUS_PLACED, transform: [20, 0, 0, 1, 0, 0, 0] },
        { instance_name: "SlicePart3.2", part_number: "SlicePart3", placement_status: STATUS_PLACED, transform: [25, 0, 0, 1, 0, 0, 0] },
        { instance_name: "SlicePart4.1", part_number: "SlicePart4", placement_status: STATUS_PLACED, transform: [30, 0, 0, 1, 0, 0, 0] },
        { instance_name: "SlicePart4.2", part_number: "SlicePart4", placement_status: STATUS_PLACED, transform: [35, 0, 0, 1, 0, 0, 0] },
      ],
    };

    await assembly.loadAssembly(doc, catalog, { autoFrame: false });
    assert.equal(assembly._instancesByGeometry.size, 4, "Geometry index tracks all 4 unique geometries");
    for (const g of geoms) {
      assert.equal(assembly._instancesByGeometry.get(g).size, 2, "Each geometry bucket holds both instances");
    }
    assert.equal(assembly._edgeQueueHead, 0, "Cursor starts at 0 before first slice");
    assert.equal(assembly._edgeQueue.length, 4, "All 4 unique parts queued");

    // Advance one slice
    await waitForMacrotasks(1);
    assert.equal(updateCallbacks, 1, "onEdgesUpdated fired once after first slice");
    assert.equal(assembly._edgeQueueHead, 1, "Cursor advanced to 1 without shifting array");
    assert.equal(assembly._edgeQueue.length, 4, "Queue length remains 4 while slicing");
    assert(assembly.geometryPool.get("SlicePart1").edges instanceof THREE.EdgesGeometry, "First part built in slice 1");
    assert.equal(assembly.geometryPool.get("SlicePart2").edges, null, "Second part deferred to later slice");

    // Drain remaining slices
    await waitForMacrotasks(6);
    assert.equal(updateCallbacks, 4, "onEdgesUpdated fired once per slice (4 slices total)");
    assert.equal(assembly._edgeQueue.length, 0, "Queue length resets to 0 after drain");
    assert.equal(assembly._edgeQueueHead, 0, "Cursor resets to 0 after drain");
    assert.equal(assembly._edgeQueuedSet.size, 0, "Queued set empty after drain");
    assert.equal(assembly._edgeTimerId, null, "Timer cleared after drain");

    for (let i = 1; i <= 4; i += 1) {
      const entry = assembly.geometryPool.get(`SlicePart${i}`);
      assert(entry.edges instanceof THREE.EdgesGeometry, `SlicePart${i} built EdgesGeometry`);
      for (let j = 1; j <= 2; j += 1) {
        const inst = assembly.getInstance(`SlicePart${i}.${j}`);
        const edgesLine = inst.children.find((c) => c.name === `SlicePart${i}.${j}__edges`);
        assert(edgesLine instanceof THREE.LineSegments, `SlicePart${i}.${j} has __edges LineSegments`);
        assert.equal(edgesLine.geometry, entry.edges, `SlicePart${i}.${j} shares pool EdgesGeometry`);
        assert.equal(edgesLine.visible, true, `SlicePart${i}.${j}__edges is visible`);
      }
    }

    assembly.dispose();
  }

  // 2. resolveIncrementalParts replaces unresolved instances and adds parts mid-generation
  {
    const assembly = new AssemblyScene(null, { edgeSliceBudgetMs: 0 });
    const geom1 = makeBoxGeom(1);
    const geom2 = makeBoxGeom(2);
    const geom3 = makeBoxGeom(3);
    let resolvePart3 = false;

    const catalog = {
      resolvePart: (partNumber) => {
        if (partNumber === "IncPart1") return { getGeometry: async () => ({ geometry: geom1 }) };
        if (partNumber === "IncPart2") return { getGeometry: async () => ({ geometry: geom2 }) };
        if (partNumber === "IncPart3" && resolvePart3) return { getGeometry: async () => ({ geometry: geom3 }) };
        return null;
      },
    };
    const doc = {
      instances: [
        { instance_name: "IncPart1.1", part_number: "IncPart1", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
        { instance_name: "IncPart2.1", part_number: "IncPart2", placement_status: STATUS_PLACED, transform: [5, 0, 0, 1, 0, 0, 0] },
        { instance_name: "IncPart3.1", part_number: "IncPart3", placement_status: STATUS_PLACED, transform: [10, 0, 0, 1, 0, 0, 0] },
        { instance_name: "IncPart3.2", part_number: "IncPart3", placement_status: STATUS_PLACED, transform: [15, 0, 0, 1, 0, 0, 0] },
      ],
    };

    await assembly.loadAssembly(doc, catalog, { autoFrame: false });
    assert.equal(assembly._instancesByGeometry.size, 2, "Only resolved parts indexed initially");
    assert.equal(assembly.getInstance("IncPart3.1").userData.placementStatus, STATUS_UNRESOLVED);

    // Let slice 1 complete (IncPart1 built, IncPart2 still queued)
    await waitForMacrotasks(1);
    assert(assembly.geometryPool.get("IncPart1").edges instanceof THREE.EdgesGeometry, "IncPart1 built in slice 1");
    assert.equal(assembly.geometryPool.get("IncPart2").edges, null, "IncPart2 still pending");
    assert.equal(assembly._edgeQueueHead, 1, "Cursor is mid-generation at 1");

    // Resolve IncPart3 mid-generation without cancelling active edge build
    resolvePart3 = true;
    const res = await assembly.resolveIncrementalParts(doc, catalog, ["IncPart3"]);
    assert.deepEqual(res.updatedInstanceNames, ["IncPart3.1", "IncPart3.2"]);
    assert.equal(assembly._instancesByGeometry.get(geom3).size, 2, "Newly resolved instances immediately indexed");
    assert(assembly._instancesByGeometry.get(geom3).has(assembly.getInstance("IncPart3.1")));
    assert(assembly._instancesByGeometry.get(geom3).has(assembly.getInstance("IncPart3.2")));

    // Let remaining slices drain
    await waitForMacrotasks(6);
    assert.equal(assembly._edgeQueue.length, 0, "Queue drained after incremental addition");
    assert.equal(assembly._edgeQueueHead, 0, "Cursor reset to 0 after incremental drain");

    for (const [instName, partName] of [["IncPart1.1", "IncPart1"], ["IncPart2.1", "IncPart2"], ["IncPart3.1", "IncPart3"], ["IncPart3.2", "IncPart3"]]) {
      const entry = assembly.geometryPool.get(partName);
      const inst = assembly.getInstance(instName);
      const edgesLine = inst.children.find((c) => c.name === `${instName}__edges`);
      assert(entry.edges instanceof THREE.EdgesGeometry, `${partName} has EdgesGeometry`);
      assert(edgesLine instanceof THREE.LineSegments, `${instName} received __edges overlay`);
      assert.equal(edgesLine.geometry, entry.edges, `${instName} shares ${partName} EdgesGeometry`);
    }

    assembly.dispose();
  }

  // 3. Replacing an instance via addInstance removes old instance and deletes empty geometry buckets
  {
    const assembly = new AssemblyScene(null);
    assembly.setEdges(false);
    const geomOld = makeBoxGeom(1);
    const geomNew = makeBoxGeom(2);
    const geomShared = makeBoxGeom(3);

    const oldSolo = assembly.addInstance(
      { instance_name: "Solo.1", part_number: "SoloOld", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
      { geometry: geomOld },
    );
    assert.equal(assembly._instancesByGeometry.get(geomOld).size, 1);
    assert(assembly._instancesByGeometry.get(geomOld).has(oldSolo));

    // Replace Solo.1 with geomNew -> geomOld bucket must be deleted (no stale BufferGeometry retention)
    const newSolo = assembly.addInstance(
      { instance_name: "Solo.1", part_number: "SoloNew", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
      { geometry: geomNew },
    );
    assert.equal(assembly._instancesByGeometry.has(geomOld), false, "Empty geometry bucket deleted on replacement");
    assert.equal(assembly._instancesByGeometry.get(geomNew).size, 1);
    assert(assembly._instancesByGeometry.get(geomNew).has(newSolo));

    // Replace one of two instances sharing geomShared -> bucket keeps only surviving instance
    const shared1 = assembly.addInstance(
      { instance_name: "Pair.1", part_number: "PairPart", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
      { geometry: geomShared },
    );
    const shared2 = assembly.addInstance(
      { instance_name: "Pair.2", part_number: "PairPart", placement_status: STATUS_PLACED, transform: [5, 0, 0, 1, 0, 0, 0] },
      { geometry: geomShared },
    );
    assert.equal(assembly._instancesByGeometry.get(geomShared).size, 2);

    assembly.addInstance(
      { instance_name: "Pair.1", part_number: "PairReplaced", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
      { geometry: geomNew },
    );
    assert.equal(assembly._instancesByGeometry.get(geomShared).size, 1, "Shared bucket retains remaining instance");
    assert.equal(assembly._instancesByGeometry.get(geomShared).has(shared1), false, "Replaced instance removed from old bucket");
    assert.equal(assembly._instancesByGeometry.get(geomShared).has(shared2), true, "Surviving instance stays in old bucket");
    assert.equal(assembly._instancesByGeometry.get(geomNew).size, 2, "New geometry bucket includes replacement");

    assembly.dispose();
  }

  // 4. setEdgeAngle rebuilds mid-build and post-build
  {
    const assembly = new AssemblyScene(null, { edgeSliceBudgetMs: 0 });
    const geoms = [makeBoxGeom(1), makeBoxGeom(2), makeBoxGeom(3)];
    const catalog = {
      resolvePart: (partNumber) => {
        const idx = Number(partNumber.replace("AnglePart", "")) - 1;
        return geoms[idx] ? { getGeometry: async () => ({ geometry: geoms[idx] }) } : null;
      },
    };
    const doc = {
      instances: [
        { instance_name: "AnglePart1.1", part_number: "AnglePart1", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
        { instance_name: "AnglePart2.1", part_number: "AnglePart2", placement_status: STATUS_PLACED, transform: [5, 0, 0, 1, 0, 0, 0] },
        { instance_name: "AnglePart3.1", part_number: "AnglePart3", placement_status: STATUS_PLACED, transform: [10, 0, 0, 1, 0, 0, 0] },
      ],
    };

    await assembly.loadAssembly(doc, catalog, { autoFrame: false });
    await waitForMacrotasks(1);
    const firstBuiltEdges = assembly.geometryPool.get("AnglePart1").edges;
    assert(firstBuiltEdges instanceof THREE.EdgesGeometry, "AnglePart1 built before setEdgeAngle");

    // Mid-build angle change cancels active build and resets cursor
    assembly.setEdgeAngle(45);
    assert.equal(assembly._edgeQueueHead, 0, "setEdgeAngle resets cursor to 0");
    assert.equal(assembly.geometryPool.get("AnglePart1").edges, null, "setEdgeAngle clears old EdgesGeometry");
    assert.equal(
      assembly.getInstance("AnglePart1.1").children.some((c) => c.name.endsWith("__edges")),
      false,
      "setEdgeAngle removes old __edges overlays",
    );

    await waitForMacrotasks(6);
    assert.equal(assembly._edgeQueue.length, 0);
    assert.equal(assembly._edgeQueueHead, 0);
    const rebuiltAt45 = assembly.geometryPool.get("AnglePart1").edges;
    assert(rebuiltAt45 instanceof THREE.EdgesGeometry, "AnglePart1 rebuilt at 45 deg");
    assert.notEqual(rebuiltAt45, firstBuiltEdges, "Rebuilt EdgesGeometry is a new object");

    // Post-build angle change rebuilds all parts cleanly
    assembly.setEdgeAngle(15);
    await waitForMacrotasks(6);
    assert.equal(assembly._edgeQueue.length, 0);
    assert.equal(assembly._edgeQueueHead, 0);
    for (let i = 1; i <= 3; i += 1) {
      const entry = assembly.geometryPool.get(`AnglePart${i}`);
      const inst = assembly.getInstance(`AnglePart${i}.1`);
      const edgesLine = inst.children.find((c) => c.name === `AnglePart${i}.1__edges`);
      assert(entry.edges instanceof THREE.EdgesGeometry, `AnglePart${i} rebuilt at 15 deg`);
      assert(edgesLine instanceof THREE.LineSegments, `AnglePart${i}.1 has rebuilt __edges`);
      assert.equal(edgesLine.geometry, entry.edges);
    }
    assert.notEqual(assembly.geometryPool.get("AnglePart1").edges, rebuiltAt45, "Post-build setEdgeAngle creates new EdgesGeometry");

    assembly.dispose();
  }

  // 5. setEdges(false) / setEdges(true) mid-build cancels and resumes cleanly
  {
    const assembly = new AssemblyScene(null, { edgeSliceBudgetMs: 0 });
    const geoms = [makeBoxGeom(1), makeBoxGeom(2), makeBoxGeom(3)];
    const catalog = {
      resolvePart: (partNumber) => {
        const idx = Number(partNumber.replace("TogglePart", "")) - 1;
        return geoms[idx] ? { getGeometry: async () => ({ geometry: geoms[idx] }) } : null;
      },
    };
    const doc = {
      instances: [
        { instance_name: "TogglePart1.1", part_number: "TogglePart1", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
        { instance_name: "TogglePart2.1", part_number: "TogglePart2", placement_status: STATUS_PLACED, transform: [5, 0, 0, 1, 0, 0, 0] },
        { instance_name: "TogglePart3.1", part_number: "TogglePart3", placement_status: STATUS_PLACED, transform: [10, 0, 0, 1, 0, 0, 0] },
      ],
    };

    await assembly.loadAssembly(doc, catalog, { autoFrame: false });
    await waitForMacrotasks(1);
    assert(assembly.geometryPool.get("TogglePart1").edges instanceof THREE.EdgesGeometry);
    assert.equal(assembly.geometryPool.get("TogglePart2").edges, null);

    // Disable edges mid-build
    assembly.setEdges(false);
    assert.equal(assembly._edgeQueue.length, 0, "setEdges(false) clears queue");
    assert.equal(assembly._edgeQueueHead, 0, "setEdges(false) resets cursor");
    assert.equal(assembly._edgeTimerId, null, "setEdges(false) cancels timer");
    const edges1 = assembly.getInstance("TogglePart1.1").children.find((c) => c.name === "TogglePart1.1__edges");
    assert.equal(edges1.visible, false, "Existing __edges overlay hidden on setEdges(false)");

    await waitForMacrotasks(4);
    assert.equal(assembly.geometryPool.get("TogglePart2").edges, null, "Deferred parts stay unbuilt while edges disabled");
    assert.equal(assembly.geometryPool.get("TogglePart3").edges, null, "Deferred parts stay unbuilt while edges disabled");

    // Re-enable edges -> resumes building remaining parts
    assembly.setEdges(true);
    assert.equal(edges1.visible, true, "Existing __edges overlay restored on setEdges(true)");
    await waitForMacrotasks(6);
    assert.equal(assembly._edgeQueue.length, 0);
    assert.equal(assembly._edgeQueueHead, 0);
    for (let i = 1; i <= 3; i += 1) {
      const entry = assembly.geometryPool.get(`TogglePart${i}`);
      const inst = assembly.getInstance(`TogglePart${i}.1`);
      const edgesLine = inst.children.find((c) => c.name === `TogglePart${i}.1__edges`);
      assert(entry.edges instanceof THREE.EdgesGeometry, `TogglePart${i} built after setEdges(true)`);
      assert(edgesLine instanceof THREE.LineSegments);
      assert.equal(edgesLine.visible, true);
      assert.equal(edgesLine.geometry, entry.edges);
    }

    assembly.dispose();
  }

  // 6. clear() and dispose() clear _instancesByGeometry, queue, and cursor
  {
    const assembly = new AssemblyScene(null, { edgeSliceBudgetMs: 0 });
    const geom1 = makeBoxGeom(1);
    const geom2 = makeBoxGeom(2);
    assembly.registerGeometry("ClearPart1", geom1);
    assembly.registerGeometry("ClearPart2", geom2);
    assembly.addInstance({ instance_name: "ClearPart1.1", part_number: "ClearPart1", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] });
    assembly.addInstance({ instance_name: "ClearPart2.1", part_number: "ClearPart2", placement_status: STATUS_PLACED, transform: [5, 0, 0, 1, 0, 0, 0] });
    assembly._schedulePendingEdges();
    await waitForMacrotasks(1);
    assert.equal(assembly._instancesByGeometry.size, 2);
    assert.equal(assembly._edgeQueueHead, 1);

    assembly.clear();
    assert.equal(assembly._instancesByGeometry.size, 0, "clear() empties _instancesByGeometry");
    assert.equal(assembly._edgeQueue.length, 0, "clear() empties _edgeQueue");
    assert.equal(assembly._edgeQueueHead, 0, "clear() resets _edgeQueueHead");
    assert.equal(assembly._edgeQueuedSet.size, 0, "clear() empties _edgeQueuedSet");
    assert.equal(assembly._edgeTimerId, null, "clear() cancels pending timer");

    // Re-add and verify dispose() cleans up everything too
    assembly.addInstance({ instance_name: "ClearPart2.1", part_number: "ClearPart2", placement_status: STATUS_PLACED, transform: [5, 0, 0, 1, 0, 0, 0] });
    assembly._schedulePendingEdges();
    assert.equal(assembly._instancesByGeometry.size, 1);

    assembly.dispose();
    assert.equal(assembly._instancesByGeometry.size, 0, "dispose() empties _instancesByGeometry");
    assert.equal(assembly._edgeQueue.length, 0, "dispose() empties _edgeQueue");
    assert.equal(assembly._edgeQueueHead, 0, "dispose() resets _edgeQueueHead");
    assert.equal(assembly._edgeTimerId, null, "dispose() cancels pending timer");
  }

  console.log("  ✓ Cached Geometry Index & O(1) Edge Queue Cursor verified");
}

console.log("\nAll 17/17 Assembly Scene Graph & Placement tests passed successfully!");
