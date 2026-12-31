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
  PART_TRANSPARENT_OPACITY,
  COLOR_ASSEMBLY_PALETTE,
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

// --- Test 14: Per-Part Transparency, Custom Color, Color Assembly & Disposal --

{
  console.log("  Testing Per-Part Transparency, Custom Color, Color Assembly & Disposal...");

  const assembly = new AssemblyScene(null);
  const sharedGeom = new THREE.BoxGeometry(2, 2, 2);
  const geomB = new THREE.BoxGeometry(3, 3, 3);
  const pooledMatA = new THREE.MeshStandardMaterial({ color: 0xcccccc, metalness: 0.1, roughness: 0.65 });
  const pooledMatB = new THREE.MeshStandardMaterial({ color: 0xaaaaaa, metalness: 0.1, roughness: 0.65 });

  assembly.registerGeometry("Housing", sharedGeom, null, null, pooledMatA);
  assembly.registerGeometry("Shaft", geomB, null, null, pooledMatB);
  // Pre-build edges so we can verify edge dimming synchronously
  assembly.geometryPool.get("Housing").edges = new THREE.EdgesGeometry(sharedGeom, 25);
  assembly.geometryPool.get("Shaft").edges = new THREE.EdgesGeometry(geomB, 25);

  assembly.addInstance({
    instance_name: "Housing.1",
    part_number: "Housing",
    placement_status: STATUS_PLACED,
    transform: [0, 0, 0, 1, 0, 0, 0],
  });
  assembly.addInstance({
    instance_name: "Housing.2",
    part_number: "Housing",
    placement_status: STATUS_PLACED,
    transform: [10, 0, 0, 1, 0, 0, 0],
  });
  assembly.addInstance({
    instance_name: "Shaft.1",
    part_number: "Shaft",
    placement_status: STATUS_PLACED,
    transform: [20, 0, 0, 1, 0, 0, 0],
  });

  const meshH1 = assembly.getInstance("Housing.1").children.find((c) => c.isMesh);
  const meshH2 = assembly.getInstance("Housing.2").children.find((c) => c.isMesh);
  const meshS1 = assembly.getInstance("Shaft.1").children.find((c) => c.isMesh);
  const edgesH1 = assembly.getInstance("Housing.1").children.find((c) => c.name.endsWith("__edges"));
  const edgesH2 = assembly.getInstance("Housing.2").children.find((c) => c.name.endsWith("__edges"));

  // 1. Untouched instances share pooled materials with 0 clones
  assert.equal(meshH1.material, pooledMatA, "Housing.1 starts on pooledMatA");
  assert.equal(meshH2.material, pooledMatA, "Housing.2 shares pooledMatA");
  assert.equal(assembly.getClonedMaterialCount(), 0, "Zero cloned materials initially");

  // 2. Per-instance transparency clones only Housing.1, leaves Housing.2 untouched
  assembly.setInstanceTransparency("Housing.1", true);
  assert.equal(assembly.getClonedMaterialCount(), 1, "Only Housing.1 has a cloned material");
  assert.notEqual(meshH1.material, pooledMatA, "Housing.1 uses cloned material");
  assert.equal(meshH2.material, pooledMatA, "Sibling Housing.2 still shares untouched pooledMatA");
  assert.equal(pooledMatA.transparent, false, "pooledMatA is never mutated in place");
  assert.equal(pooledMatA.opacity, 1.0, "pooledMatA opacity remains 1.0");
  assert.equal(meshH1.material.transparent, true, "Housing.1 cloned material is transparent");
  assertClose(meshH1.material.opacity, PART_TRANSPARENT_OPACITY, "Housing.1 opacity is 0.35");
  assert.equal(meshH1.material.depthWrite, false, "Housing.1 depthWrite is false");
  assert.equal(edgesH1.material, assembly.ghostEdgesMaterial, "Housing.1 edges dimmed to ghostEdgesMaterial");
  assert.equal(edgesH2.material, assembly.edgesMaterial, "Housing.2 edges stay normal");

  // Track disposal of Housing.1 cloned material when toggled back to solid
  let h1Disposed = 0;
  const h1ClonedMat = meshH1.material;
  const origH1Dispose = h1ClonedMat.dispose.bind(h1ClonedMat);
  h1ClonedMat.dispose = () => {
    h1Disposed += 1;
    origH1Dispose();
  };
  assembly.toggleInstanceTransparency("Housing.1");
  assert.equal(h1Disposed, 1, "Returning instance to solid disposes cloned material");
  assert.equal(meshH1.material, pooledMatA, "Housing.1 restored to pooledMatA");
  assert.equal(edgesH1.material, assembly.edgesMaterial, "Housing.1 edges restored to edgesMaterial");
  assert.equal(assembly.getClonedMaterialCount(), 0, "Zero cloned materials after restoring");

  // 3. Color Assembly assigns deterministic colors grouped by partNumber
  const partMap = assembly.colorAssembly();
  assert.equal(partMap.size, 2, "Two distinct part numbers colored");
  assert.notEqual(partMap.get("Housing"), partMap.get("Shaft"), "Distinct parts get distinct colors");
  assert.equal(
    assembly.getInstanceAppearance("Housing.1").color,
    assembly.getInstanceAppearance("Housing.2").color,
    "Repeated instances of Housing share the same color"
  );
  assert.equal(
    `#${meshH1.material.color.getHexString()}`,
    partMap.get("Housing"),
    "Housing.1 material color matches palette assignment"
  );
  assert.equal(
    `#${meshS1.material.color.getHexString()}`,
    partMap.get("Shaft"),
    "Shaft.1 material color matches palette assignment"
  );
  assert.equal(pooledMatA.color.getHex(), 0xcccccc, "pooledMatA color is never mutated");

  // 4. Custom color + transparency preserved across Ghost Others on/off
  assembly.setInstanceColor("Housing.1", "#d55e00");
  assembly.setInstanceTransparency("Housing.1", true);
  const h1BeforeGhostMat = meshH1.material;
  assembly.ghostOthers("Shaft.1", true);
  assert.equal(meshH1.material, assembly.ghostMaterial, "Housing.1 uses ghostMaterial while Shaft.1 is solid target");
  assert.notEqual(meshS1.material, assembly.ghostMaterial, "Shaft.1 remains non-ghosted");
  assembly.clearGhosting();
  assert.equal(meshH1.material, h1BeforeGhostMat, "clearGhosting restores Housing.1 custom cloned material");
  assert.equal(meshH1.material.transparent, true, "Housing.1 stays transparent after clearGhosting");
  assert.equal(`#${meshH1.material.color.getHexString()}`, "#d55e00", "Housing.1 stays custom colored after clearGhosting");
  assert.equal(edgesH1.material, assembly.ghostEdgesMaterial, "Housing.1 edges stay dimmed after clearGhosting");

  // 5. applyMaterialPreset and setWireframe preserve overrides cleanly
  assembly.applyMaterialPreset("cad-gray", { color: 0xb4b4b4, metalness: 0.0, roughness: 0.8 });
  assert.equal(`#${meshH1.material.color.getHexString()}`, "#d55e00", "cad-gray preset preserves custom color override");
  assert.equal(meshH1.material.transparent, true, "cad-gray preset preserves transparency override");
  assertClose(meshH1.material.roughness, 0.8, "cad-gray preset updates roughness on overridden material");
  assembly.setWireframe(true);
  assert.equal(meshH1.material.wireframe, true, "setWireframe updates overridden material");
  assembly.setWireframe(false);
  assert.equal(meshH1.material.wireframe, false, "setWireframe(false) clears wireframe on overridden material");

  // 6. resetAppearance restores base materials and disposes all cloned materials
  const disposedCount = assembly.resetAppearance();
  assert.equal(disposedCount, 3, "resetAppearance disposes all 3 cloned materials");
  assert.equal(assembly.getClonedMaterialCount(), 0, "Zero cloned materials after resetAppearance");
  assert.equal(assembly.hasAppearanceOverrides(), false, "hasAppearanceOverrides is false after resetAppearance");
  assert.equal(meshH1.material, pooledMatA, "Housing.1 back on pooledMatA");
  assert.equal(meshS1.material, pooledMatB, "Shaft.1 back on pooledMatB");

  // 7. dispose() disposes active cloned materials with zero leaks
  assembly.setAllTransparent(true);
  assert.equal(assembly.areAllTransparent(), true, "areAllTransparent() true after setAllTransparent(true)");
  assert.equal(assembly.getClonedMaterialCount(), 3, "3 cloned materials active before dispose()");
  let disposeCalls = 0;
  for (const inst of assembly.instances.values()) {
    const m = inst.children.find((c) => c.isMesh).material;
    const orig = m.dispose.bind(m);
    m.dispose = () => {
      disposeCalls += 1;
      orig();
    };
  }
  assembly.dispose();
  assert.equal(disposeCalls, 3, "dispose() disposes every active cloned material");
  assert.equal(assembly.getClonedMaterialCount(), 0, "Zero leaked cloned materials after dispose()");
  assert.equal(assembly.hasAppearanceOverrides(), false, "Zero leaked override entries after dispose()");
  assert.equal(COLOR_ASSEMBLY_PALETTE.length >= 8, true, "Curated palette has at least 8 distinct colors");

  console.log("  ✓ Per-Part Transparency, Custom Color, Color Assembly & Disposal verified");
}

console.log("\nAll 14/14 Assembly Scene Graph & Placement tests passed successfully!");
