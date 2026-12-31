import assert from "node:assert/strict";
import test from "node:test";

import { computeComponents } from "../site/viewer/cadviews.js";
import {
  AssemblyScene,
  buildBufferGeometry,
  STATUS_PLACED,
} from "../site/viewer/assembly_scene.js";
import {
  AssemblyUI,
  createInspectorElement,
  createMinimalDocument,
  renderInspectorHtml,
} from "../site/viewer/assembly_ui.js";
import * as geometryMetricsModule from "../site/viewer/geometry_metrics.js";
import {
  computeComponentMetrics,
  computeGeometryMetrics,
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

  // 1. HTML string renderer (fallback metrics without summary.mass_properties withholds volume)
  const html = renderInspectorHtml(instance, { metrics: openMetrics });
  assert.ok(html.includes("Geometric &amp; mass properties"));
  assert.ok(html.includes("10.0 × 20.0 × 30.0 mm"));
  assert.ok(html.includes("1,900.0 mm²"));
  assert.ok(html.includes("Open shell"));
  assert.ok(!html.includes("mm³"), "fallback path must withhold volume");

  // 2. DOM element renderer (single unified section, no separate Geometry section)
  const doc = createMinimalDocument();
  const el = createInspectorElement(instance, { metrics: openMetrics }, doc);
  assert.ok(el.innerHTML.includes("Geometric &amp; mass properties"));
  assert.ok(el.innerHTML.includes("Open shell"));
  assert.ok(!el.innerHTML.includes("inspector-geometry"));

  // 3. Resolved part WITH summary.mass_properties skips ensurePartMetrics completely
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
  assert.equal(sceneWithMass.getPartMetrics("Bracket"), null);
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
