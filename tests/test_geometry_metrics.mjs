import assert from "node:assert/strict";
import test from "node:test";

import { computeComponents } from "../site/viewer/cadviews.js";
import {
  AssemblyScene,
  GeometryPool,
  buildBufferGeometry,
  STATUS_PLACED,
} from "../site/viewer/assembly_scene.js";
import {
  AssemblyUI,
  createInspectorElement,
} from "../site/viewer/assembly_ui.js";
import { createMinimalDocument } from "./helpers/mock_dom.mjs";
import * as geometryMetricsModule from "../site/viewer/geometry_metrics.js";
import {
  computeComponentMetrics,
  computeGeometryMetrics,
  deriveGeometryMetricsFromSummary,
  formatClosureLabel,
  formatDimensions,
} from "../site/viewer/geometry_metrics.js";
import {
  formatArea,
  formatExtents,
  formatVolume,
} from "../site/viewer/mass_properties.js";
import { formatSizeReadout } from "../site/viewer/measure.js";

/**
 * Builds an indexed box mesh [ox, ox+sx] x [oy, oy+sy] x [oz, oz+sz]
 * with outward-facing triangles (8 vertices, 12 triangles).
 */
function makeBoxMesh(sx = 1, sy = 1, sz = 1, ox = 0, oy = 0, oz = 0, openTop = false) {
  const vertices = new Float32Array([
    ox, oy, oz,
    ox + sx, oy, oz,
    ox + sx, oy + sy, oz,
    ox, oy + sy, oz,
    ox, oy, oz + sz,
    ox + sx, oy, oz + sz,
    ox + sx, oy + sy, oz + sz,
    ox, oy + sy, oz + sz,
  ]);
  const faces = [
    // bottom (z = oz, normal -Z)
    0, 2, 1, 0, 3, 2,
    // front (y = oy, normal -Y)
    0, 1, 5, 0, 5, 4,
    // right (x = ox+sx, normal +X)
    1, 2, 6, 1, 6, 5,
    // back (y = oy+sy, normal +Y)
    2, 3, 7, 2, 7, 6,
    // left (x = ox, normal -X)
    3, 0, 4, 3, 4, 7,
  ];
  if (!openTop) {
    // top (z = oz+sz, normal +Z)
    faces.push(4, 5, 6, 4, 6, 7);
  }
  return { vertices, triangles: new Uint32Array(faces) };
}

test("unit cube (closed manifold) computes exact dimensions, surface area, and volume", async () => {
  const { vertices, triangles } = makeBoxMesh(1, 1, 1);
  const metrics = await computeGeometryMetrics(vertices, triangles, {
    manifold: true,
    closed: true,
  });

  assert.equal(metrics.vertexCount, 8);
  assert.equal(metrics.triangleCount, 12);
  assert.deepEqual(metrics.dimensions, [1, 1, 1]);
  assert.ok(Math.abs(metrics.surfaceArea - 6) < 1e-6, `expected area 6, got ${metrics.surfaceArea}`);
  assert.ok(Math.abs(metrics.volume - 1) < 1e-6, `expected volume 1, got ${metrics.volume}`);
  assert.equal(metrics.closureStatus, "closed-manifold");
  assert.equal(metrics.volumeUnavailableReason, null);
  assert.equal(formatDimensions(metrics.dimensions), "1.0 × 1.0 × 1.0 mm");
  assert.equal(formatExtents(metrics.boundingBox, "mm"), "1.0 × 1.0 × 1.0 mm");
  assert.equal(formatArea(metrics.surfaceArea, "mm"), "6.0 mm²");
  assert.equal(formatVolume(metrics.volume, "mm"), "1.0 mm³");
  assert.equal(formatClosureLabel(metrics.closureStatus), "Closed manifold");
});

test("translated mesh far from origin preserves accurate dimensions, area, and volume", async () => {
  const { vertices, triangles } = makeBoxMesh(2, 3, 5, 10000, -5000, 2500);
  const metrics = await computeGeometryMetrics(vertices, triangles, {
    manifold: true,
    closed: true,
  });

  assert.ok(Math.abs(metrics.dimensions[0] - 2) < 1e-3);
  assert.ok(Math.abs(metrics.dimensions[1] - 3) < 1e-3);
  assert.ok(Math.abs(metrics.dimensions[2] - 5) < 1e-3);
  assert.ok(Math.abs(metrics.surfaceArea - 62) < 1e-2, `expected area 62, got ${metrics.surfaceArea}`);
  assert.ok(Math.abs(metrics.volume - 30) < 1e-2, `expected volume 30, got ${metrics.volume}`);
});

test("open shell computes accurate dimensions and surface area and guards volume", async () => {
  const { vertices, triangles } = makeBoxMesh(1, 1, 1, 0, 0, 0, true);
  const metrics = await computeGeometryMetrics(vertices, triangles, {
    manifold: true,
    closed: false,
  });

  assert.equal(metrics.triangleCount, 10);
  assert.deepEqual(metrics.dimensions, [1, 1, 1]);
  assert.ok(Math.abs(metrics.surfaceArea - 5) < 1e-6, `expected area 5, got ${metrics.surfaceArea}`);
  assert.equal(metrics.volume, null, "open shell must never report a signed volume");
  assert.equal(metrics.closureStatus, "open-shell");
  assert.equal(metrics.volumeUnavailableReason, "open shell");
  assert.equal(formatClosureLabel(metrics.closureStatus), "Open shell");
});

test("non-manifold and unverified meshes guard volume explicitly", async () => {
  const { vertices, triangles } = makeBoxMesh(2, 2, 2);
  const nonManifold = await computeGeometryMetrics(vertices, triangles, {
    manifold: false,
    closed: false,
  });
  assert.equal(nonManifold.volume, null);
  assert.equal(nonManifold.closureStatus, "non-manifold");
  assert.equal(nonManifold.volumeUnavailableReason, "non-manifold mesh");

  const unverified = await computeGeometryMetrics(vertices, triangles, {});
  assert.equal(unverified.volume, null);
  assert.equal(unverified.closureStatus, "unverified");
  assert.equal(unverified.volumeUnavailableReason, "closure unverified");
});

test("multi-component mesh computes accurate per-component dimensions and surface area", async () => {
  const boxA = makeBoxMesh(1, 2, 3, 0, 0, 0);
  const boxB = makeBoxMesh(4, 5, 6, 100, 0, 0);

  const vertices = new Float32Array(boxA.vertices.length + boxB.vertices.length);
  vertices.set(boxA.vertices, 0);
  vertices.set(boxB.vertices, boxA.vertices.length);

  const vOffset = boxA.vertices.length / 3;
  const triangles = new Uint32Array(boxA.triangles.length + boxB.triangles.length);
  triangles.set(boxA.triangles, 0);
  for (let i = 0; i < boxB.triangles.length; i++) {
    triangles[boxA.triangles.length + i] = boxB.triangles[i] + vOffset;
  }

  const comps = await computeComponents(vertices.length / 3, triangles);
  assert.equal(comps.count, 2);

  const perComp = await computeComponentMetrics(vertices, triangles, comps.labels, comps.count);
  assert.equal(perComp.length, 2);

  // Component 0: 1 x 2 x 3 -> surface area = 2*(2 + 6 + 3) = 22
  assert.equal(perComp[0].triangleCount, 12);
  assert.deepEqual(perComp[0].dimensions, [1, 2, 3]);
  assert.ok(Math.abs(perComp[0].surfaceArea - 22) < 1e-5);

  // Component 1: 4 x 5 x 6 -> surface area = 2*(20 + 30 + 24) = 148
  assert.equal(perComp[1].triangleCount, 12);
  assert.deepEqual(perComp[1].dimensions, [4, 5, 6]);
  assert.ok(Math.abs(perComp[1].surfaceArea - 148) < 1e-5);
});

test("chunked passes yield between triangle slices", async () => {
  const { vertices, triangles } = makeBoxMesh(1, 1, 1);
  let yields = 0;
  const yieldFrame = (cb) => {
    yields += 1;
    cb();
  };

  const metrics = await computeGeometryMetrics(vertices, triangles, {
    manifold: true,
    closed: true,
    chunk: 4,
    yieldFrame,
  });

  assert.equal(yields, 2, "12 triangles with chunk=4 should yield twice");
  assert.ok(Math.abs(metrics.volume - 1) < 1e-6);
});

test("formatSizeReadout matches viewer toolbar convention", () => {
  assert.equal("formatSizeReadout" in geometryMetricsModule, false);
  assert.equal("formatArea" in geometryMetricsModule, false);
  assert.equal("formatVolume" in geometryMetricsModule, false);
  assert.equal(
    formatSizeReadout({ min: [0, 0, 0], max: [142.5, 86, 34.2] }, "mm"),
    "size 142.5 × 86 × 34.2 mm (assumed file units: mm)",
  );
  assert.equal(formatSizeReadout(null, "mm"), "");
});

test("GeometryPool caches computed metrics once per unique part across repeated instances", async () => {
  const scene = new AssemblyScene(null);
  const { vertices, triangles } = makeBoxMesh(10, 20, 30);
  const geom = buildBufferGeometry(vertices, triangles);

  scene.registerGeometry("Bracket", geom, null, {
    vertex_count: 8,
    triangle_count: 12,
    mesh: { manifold: true, closed: true },
  });

  scene.addInstance({
    instance_name: "Bracket.1",
    part_number: "Bracket",
    placement_status: STATUS_PLACED,
    transform: [0, 0, 0, 1, 0, 0, 0],
  });
  scene.addInstance({
    instance_name: "Bracket.2",
    part_number: "Bracket",
    placement_status: STATUS_PLACED,
    transform: [50, 0, 0, 1, 0, 0, 0],
  });

  assert.equal(scene.getPartMetrics("Bracket"), null, "metrics start uncomputed until requested");

  let yields = 0;
  const [m1, m2] = await Promise.all([
    scene.ensurePartMetrics("Bracket", {
      chunk: 4,
      yieldFrame: (cb) => {
        yields += 1;
        setTimeout(cb, 0);
      },
    }),
    scene.ensurePartMetrics("Bracket", {
      chunk: 4,
      yieldFrame: (cb) => {
        yields += 1;
        setTimeout(cb, 0);
      },
    }),
  ]);

  assert.strictEqual(m1, m2, "concurrent requests must share one computation");
  assert.equal(yields, 2, "only one chunked computation should execute");
  assert.strictEqual(scene.getPartMetrics("Bracket"), m1);
  assert.strictEqual(await scene.ensurePartMetrics("bracket"), m1, "case-insensitive cache hit");
  assert.deepEqual(m1.dimensions, [10, 20, 30]);
  assert.ok(Math.abs(m1.surfaceArea - 2200) < 1e-4);
  assert.ok(Math.abs(m1.volume - 6000) < 1e-4);

  scene.dispose();
});

test("Instance Inspector renders Geometry section in HTML, DOM, and AssemblyUI selection", async () => {
  const instance = {
    instance_name: "Bracket.1",
    part_number: "Bracket",
    placement_status: STATUS_PLACED,
    pairing_rule: "triple",
    transform: [10, 20, 30, 1, 0, 0, 0],
  };
  const openMetrics = {
    vertexCount: 8,
    triangleCount: 10,
    boundingBox: { min: [0, 0, 0], max: [10, 20, 30] },
    dimensions: [10, 20, 30],
    surfaceArea: 1900,
    volume: null,
    closureStatus: "open-shell",
    volumeUnavailableReason: "open shell",
  };

  // 1. DOM element renderer (fallback metrics without summary.mass_properties withholds volume)
  const doc = createMinimalDocument();
  const el = createInspectorElement(instance, { metrics: openMetrics }, doc);
  assert.ok(el.innerHTML.includes("Geometric &amp; mass properties"));
  assert.ok(el.innerHTML.includes("10.0 × 20.0 × 30.0 mm"));
  assert.ok(el.innerHTML.includes("1,900.0 mm²"));
  assert.ok(el.innerHTML.includes("Open shell"));
  assert.ok(!el.innerHTML.includes("mm³"), "fallback path must withhold volume");
  assert.ok(!el.innerHTML.includes("inspector-geometry"));

  // 2. Resolved part WITH summary.mass_properties skips ensurePartMetrics completely
  const sceneWithMass = new AssemblyScene(null);
  const { vertices, triangles } = makeBoxMesh(2, 4, 6);
  sceneWithMass.registerGeometry("Bracket", buildBufferGeometry(vertices, triangles), null, {
    vertex_count: 8,
    triangle_count: 12,
    bounding_box: { min: [0, 0, 0], max: [2, 4, 6] },
    mass_properties: {
      surface_area: 88,
      volume: 48,
      centroid: [1, 2, 3],
      volume_valid: true,
      volume_invalid_reason: null,
    },
  });
  sceneWithMass.addInstance(instance);

  let ensureCalledWithMass = 0;
  const origEnsure = sceneWithMass.ensurePartMetrics.bind(sceneWithMass);
  sceneWithMass.ensurePartMetrics = (...args) => {
    ensureCalledWithMass += 1;
    return origEnsure(...args);
  };

  const treeContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");
  const uiWithMass = new AssemblyUI({
    document: doc,
    treeContainer,
    inspectorContainer,
    scene: sceneWithMass,
  });
  uiWithMass.setAssembly({
    product_name: "Test.CATProduct",
    instances: [instance],
  });

  uiWithMass.selectInstance("Bracket.1");
  await new Promise((resolve) => setTimeout(resolve, 10));

  assert.equal(ensureCalledWithMass, 0, "resolved part with summary.mass_properties must skip ensurePartMetrics");
  // Metrics come from the decoded summary, not from a triangle walk.
  assert.equal(sceneWithMass.getPartMetrics("Bracket").volume, 48);
  assert.equal(sceneWithMass.getPartMetrics("Bracket").closureStatus, "unverified");
  const renderedMass = inspectorContainer.innerHTML;
  assert.ok(renderedMass.includes("Geometric &amp; mass properties"));
  assert.ok(!renderedMass.includes("inspector-geometry"));
  assert.ok(renderedMass.includes("2.0 × 4.0 × 6.0 mm"));
  assert.ok(renderedMass.includes("88.0 mm²"));
  assert.ok(renderedMass.includes("48.0 mm³"));
  sceneWithMass.dispose();

  // 4. Predecoded flat-assembly part WITHOUT summary.mass_properties runs fallback and withholds volume
  const flatScene = new AssemblyScene(null);
  flatScene.registerGeometry("FlatBracket", buildBufferGeometry(vertices, triangles), null, {
    vertex_count: 8,
    triangle_count: 12,
  });
  const flatInst = {
    instance_name: "FlatBracket",
    part_number: "FlatBracket",
    placement_status: STATUS_PLACED,
    vertex_count: 8,
    triangle_count: 12,
  };
  flatScene.addInstance(flatInst);

  const flatInspector = doc.createElement("div");
  const flatUi = new AssemblyUI({
    document: doc,
    treeContainer: doc.createElement("div"),
    inspectorContainer: flatInspector,
    scene: flatScene,
  });
  flatUi.setAssembly({
    product_name: "FlatPreview",
    flat_preview: true,
    instances: [flatInst],
  });

  flatUi.selectInstance("FlatBracket");
  await flatScene.ensurePartMetrics("FlatBracket");
  await new Promise((resolve) => setTimeout(resolve, 10));

  const flatRendered = flatInspector.innerHTML;
  assert.ok(flatRendered.includes("Geometric &amp; mass properties"));
  assert.ok(flatRendered.includes("2.0 × 4.0 × 6.0 mm"), "fallback must show extents");
  assert.ok(flatRendered.includes("88.0 mm²"), "fallback must show surface area");
  assert.ok(!flatRendered.includes("48.0 mm³"), "fallback must not fabricate volume");

  flatScene.dispose();
});

test("deriveGeometryMetricsFromSummary maps valid closed solid in O(1)", () => {
  const summary = {
    vertex_count: 8,
    triangle_count: 12,
    bounding_box: { min: [-10, 5, 0], max: [10, 25, 30] },
    mesh: { manifold: true, closed: true, oriented: true },
    mass_properties: {
      surface_area: 3200.5,
      volume: 12000.25,
      centroid: [0, 15, 15],
      volume_valid: true,
      volume_invalid_reason: null,
    },
  };

  const metrics = deriveGeometryMetricsFromSummary(summary);
  assert.deepEqual(metrics, {
    vertexCount: 8,
    triangleCount: 12,
    boundingBox: { min: [-10, 5, 0], max: [10, 25, 30] },
    dimensions: [20, 20, 30],
    surfaceArea: 3200.5,
    volume: 12000.25,
    closureStatus: "closed-manifold",
    volumeUnavailableReason: null,
  });
  assert.equal(formatDimensions(metrics.dimensions), "20.0 × 20.0 × 30.0 mm");
  assert.equal(formatArea(metrics.surfaceArea), "3,200.5 mm²");
  assert.equal(formatVolume(metrics.volume), "12,000.3 mm³");
});

test("deriveGeometryMetricsFromSummary guards open shells, non-manifold, and Rust volume_invalid_reason codes", () => {
  const openShell = deriveGeometryMetricsFromSummary({
    vertex_count: 8,
    triangle_count: 10,
    bounding_box: { min: [0, 0, 0], max: [1, 1, 1] },
    mesh: { manifold: true, closed: false, oriented: true },
    mass_properties: {
      surface_area: 5,
      volume: null,
      centroid: null,
      volume_valid: false,
      volume_invalid_reason: "open-shell",
    },
  });
  assert.equal(openShell.surfaceArea, 5);
  assert.equal(openShell.volume, null);
  assert.equal(openShell.closureStatus, "open-shell");
  assert.equal(openShell.volumeUnavailableReason, "open shell");
  assert.equal(formatVolume(openShell.volume), "—");

  const nonManifold = deriveGeometryMetricsFromSummary({
    vertex_count: 10,
    triangle_count: 14,
    bounding_box: { min: [0, 0, 0], max: [2, 2, 2] },
    mesh: { manifold: false, closed: false, oriented: false },
    mass_properties: {
      surface_area: 24,
      volume: null,
      centroid: null,
      volume_valid: false,
      volume_invalid_reason: "not-manifold",
    },
  });
  assert.equal(nonManifold.volume, null);
  assert.equal(nonManifold.closureStatus, "non-manifold");
  assert.equal(nonManifold.volumeUnavailableReason, "non-manifold mesh");
  assert.equal(formatVolume(nonManifold.volume), "—");

  // Closed manifold where Rust rejects volume due to inconsistent winding
  const notOriented = deriveGeometryMetricsFromSummary({
    vertex_count: 8,
    triangle_count: 12,
    bounding_box: { min: [0, 0, 0], max: [1, 1, 1] },
    mesh: { manifold: true, closed: true, oriented: false },
    mass_properties: {
      surface_area: 6,
      volume: null,
      centroid: null,
      volume_valid: false,
      volume_invalid_reason: "not-oriented",
    },
  });
  assert.equal(notOriented.closureStatus, "closed-manifold");
  assert.equal(notOriented.volume, null, "not-oriented mesh must never emit volume");
  assert.equal(notOriented.volumeUnavailableReason, "inconsistent face winding");
  assert.equal(formatVolume(notOriented.volume), "—");

  // Closed manifold where Rust rejects volume due to overlapping/ambiguous shells
  const ambiguous = deriveGeometryMetricsFromSummary({
    vertex_count: 16,
    triangle_count: 24,
    bounding_box: { min: [0, 0, 0], max: [4, 4, 4] },
    mesh: { manifold: true, closed: true, oriented: true },
    mass_properties: {
      surface_area: 96,
      volume: null,
      centroid: null,
      volume_valid: false,
      volume_invalid_reason: "ambiguous-shells",
    },
  });
  assert.equal(ambiguous.closureStatus, "closed-manifold");
  assert.equal(ambiguous.volume, null, "ambiguous-shells must never emit volume");
  assert.equal(ambiguous.volumeUnavailableReason, "ambiguous or overlapping shells");
  assert.equal(formatVolume(ambiguous.volume), "—");

  // Closed manifold with zero enclosed volume
  const zeroVol = deriveGeometryMetricsFromSummary({
    vertex_count: 8,
    triangle_count: 12,
    bounding_box: { min: [0, 0, 0], max: [1, 1, 0] },
    mesh: { manifold: true, closed: true, oriented: true },
    mass_properties: {
      surface_area: 2,
      volume: null,
      centroid: null,
      volume_valid: false,
      volume_invalid_reason: "zero-volume",
    },
  });
  assert.equal(zeroVol.volume, null);
  assert.equal(zeroVol.volumeUnavailableReason, "zero enclosed volume");
});

test("deriveGeometryMetricsFromSummary returns null when mass_properties or bounding_box is missing or non-finite", () => {
  assert.equal(deriveGeometryMetricsFromSummary(null), null);
  assert.equal(deriveGeometryMetricsFromSummary({}), null);
  assert.equal(
    deriveGeometryMetricsFromSummary({
      bounding_box: { min: [0, 0, 0], max: [1, 1, 1] },
      mesh: { manifold: true, closed: true },
    }),
    null,
    "missing mass_properties must fall back to computeGeometryMetrics",
  );
  assert.equal(
    deriveGeometryMetricsFromSummary({
      mass_properties: { surface_area: 6, volume: 1, volume_valid: true },
      mesh: { manifold: true, closed: true },
    }),
    null,
    "missing bounding_box must fall back to computeGeometryMetrics",
  );
  assert.equal(
    deriveGeometryMetricsFromSummary({
      bounding_box: { min: [0, 0, NaN], max: [1, 1, 1] },
      mass_properties: { surface_area: 6, volume: 1, volume_valid: true },
    }),
    null,
    "non-finite bounding_box must fall back",
  );
  assert.equal(
    deriveGeometryMetricsFromSummary({
      bounding_box: { min: [0, 0, 0], max: [1, 1, 1] },
      mass_properties: { surface_area: Infinity, volume: 1, volume_valid: true },
    }),
    null,
    "non-finite surface_area must fall back",
  );

  // Fallback counts are used when summary omits vertex_count / triangle_count
  const withFallback = deriveGeometryMetricsFromSummary(
    {
      bounding_box: { min: [0, 0, 0], max: [2, 3, 4] },
      mass_properties: { surface_area: 52, volume: 24, volume_valid: true },
      mesh: { manifold: true, closed: true },
    },
    { vertexCount: 8, triangleCount: 12 },
  );
  assert.equal(withFallback.vertexCount, 8);
  assert.equal(withFallback.triangleCount, 12);
  assert.equal(withFallback.volume, 24);
});

test("GeometryPool and AssemblyScene reuse WASM summary metrics in O(1) with zero triangle yields", async () => {
  const scene = new AssemblyScene(null);
  const { vertices, triangles } = makeBoxMesh(10, 20, 30);
  const geom = buildBufferGeometry(vertices, triangles);

  scene.registerGeometry("WasmPart", geom, null, {
    vertex_count: 8,
    triangle_count: 12,
    bounding_box: { min: [0, 0, 0], max: [10, 20, 30] },
    mesh: { manifold: true, closed: true, oriented: true },
    mass_properties: {
      surface_area: 2200,
      volume: 6000,
      centroid: [5, 10, 15],
      volume_valid: true,
      volume_invalid_reason: null,
    },
  });

  // Immediately available synchronously without calling ensurePartMetrics
  const cached = scene.getPartMetrics("WasmPart");
  assert.ok(cached, "WASM summary metrics must be populated immediately on registerGeometry");
  assert.deepEqual(cached.dimensions, [10, 20, 30]);
  assert.equal(cached.surfaceArea, 2200);
  assert.equal(cached.volume, 6000);
  assert.equal(cached.closureStatus, "closed-manifold");

  let yields = 0;
  const ensured = await scene.ensurePartMetrics("WasmPart", {
    chunk: 1,
    yieldFrame: (cb) => {
      yields += 1;
      cb();
    },
  });
  assert.strictEqual(ensured, cached);
  assert.equal(yields, 0, "O(1) WASM metrics must not iterate triangles or yield frames");

  // AssemblyUI.selectInstance must render Geometry synchronously without loading flash
  const doc = createMinimalDocument();
  const instance = {
    instance_name: "WasmPart.1",
    part_number: "WasmPart",
    placement_status: STATUS_PLACED,
    transform: [0, 0, 0, 1, 0, 0, 0],
  };
  scene.addInstance(instance);
  const ui = new AssemblyUI({
    document: doc,
    treeContainer: doc.createElement("div"),
    inspectorContainer: doc.createElement("div"),
    scene,
  });
  ui.setAssembly({ product_name: "WasmAsm.CATProduct", instances: [instance] });
  ui.selectInstance("WasmPart.1");

  const syncHtml = ui.inspectorContainer.innerHTML;
  assert.ok(
    !syncHtml.includes("Computing geometric properties"),
    "inspector must not flash loading state when WASM metrics are cached",
  );
  assert.ok(syncHtml.includes("10.0 × 20.0 × 30.0 mm"));
  assert.ok(syncHtml.includes("2,200.0 mm²"));
  assert.ok(syncHtml.includes("6,000.0 mm³"));

  scene.dispose();
});

test("geometry_metrics formatDimensions and Instance Inspector convert dimensions, area, and volume across mm, cm, and in", () => {
  // 25.4 mm × 50.8 mm × 76.2 mm = 1 in × 2 in × 3 in
  // surface area = 2*(25.4*50.8 + 50.8*76.2 + 25.4*76.2) = 14,193.52 mm² = 22.0 in²
  // volume = 25.4 * 50.8 * 76.2 = 98,322.384 mm³ = 6.0 in³
  const dimsMm = [25.4, 50.8, 76.2];
  const areaMm2 = 2 * (25.4 * 50.8 + 50.8 * 76.2 + 25.4 * 76.2);
  const volMm3 = 25.4 * 50.8 * 76.2;
  const metrics = {
    vertexCount: 8,
    triangleCount: 12,
    boundingBox: { min: [0, 0, 0], max: dimsMm },
    dimensions: dimsMm,
    surfaceArea: areaMm2,
    volume: volMm3,
    closureStatus: "closed-manifold",
    volumeUnavailableReason: null,
  };

  assert.equal(formatDimensions(dimsMm, true, "mm"), "25.4 × 50.8 × 76.2 mm");
  assert.equal(formatDimensions(dimsMm, true, "cm"), "2.54 × 5.08 × 7.62 cm");
  assert.equal(formatDimensions(dimsMm, true, "in"), "1.0 × 2.0 × 3.0 in");
  assert.equal(formatDimensions(dimsMm, false, "in"), "1.0 × 2.0 × 3.0");

  assert.equal(formatArea(areaMm2, "cm"), "141.94 cm²");
  assert.equal(formatArea(areaMm2, "in"), "22.00 in²");

  assert.equal(formatVolume(volMm3, "cm"), "98.32 cm³");
  assert.equal(formatVolume(volMm3, "in"), "6.00 in³");

  const doc = createMinimalDocument();
  const el = createInspectorElement(
    {
      instance_name: "Block.1",
      part_number: "Block",
      placement_status: STATUS_PLACED,
      transform: [0, 0, 0, 1, 0, 0, 0],
    },
    {
      metrics,
      boundingBox: { min: [0, 0, 0], max: dimsMm },
      massProperties: {
        surface_area: areaMm2,
        volume: volMm3,
        volume_valid: true,
        volume_invalid_reason: null,
        centroid: [12.7, 25.4, 38.1],
      },
      unit: "in",
    },
    doc,
  );
  assert.ok(el.innerHTML.includes("1.00 × 2.00 × 3.00 in"));
  assert.ok(el.innerHTML.includes("22.00 in²"));
  assert.ok(el.innerHTML.includes("6.00 in³"));
});

test("GeometryPool safely guards partial mock geometries without getAttribute", async () => {
  const pool = new GeometryPool();
  pool.set("MockBox", {
    geometry: { dispose() {} },
    summary: {
      bounding_box: { min: [0, 0, 0], max: [20, 100, 60] },
      mass_properties: {
        surface_area: 18400,
        volume: 120000,
        centroid: [10, 50, 30],
        volume_valid: true,
        volume_invalid_reason: null,
      },
    },
  });

  const cached = pool.getMetrics("MockBox");
  assert.ok(cached);
  assert.deepEqual(cached.dimensions, [20, 100, 60]);
  assert.equal(cached.surfaceArea, 18400);
  assert.equal(cached.volume, 120000);
  assert.strictEqual(await pool.computeMetrics("MockBox"), cached);

  // Partial mock without WASM mass_properties returns null instead of throwing
  pool.set("MockNoMass", {
    geometry: { dispose() {} },
    summary: { vertex_count: 8, triangle_count: 12 },
  });
  assert.equal(pool.getMetrics("MockNoMass"), null);
  assert.equal(await pool.computeMetrics("MockNoMass"), null);
});
