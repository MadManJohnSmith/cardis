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
} from "../site/viewer/assembly_ui.js";
import {
  computeComponentMetrics,
  computeGeometryMetrics,
  formatArea,
  formatClosureLabel,
  formatDimensions,
  formatSizeReadout,
  formatVolume,
  geometryUnitNote,
} from "../site/viewer/geometry_metrics.js";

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
  assert.equal(formatArea(metrics.surfaceArea), "6.0 mm²");
  assert.equal(formatVolume(metrics), "1.0 mm³");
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
  assert.equal(formatVolume(metrics), "Unavailable (open shell)");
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
  assert.equal(formatVolume(nonManifold), "Unavailable (non-manifold mesh)");

  const unverified = await computeGeometryMetrics(vertices, triangles, {});
  assert.equal(unverified.volume, null);
  assert.equal(unverified.closureStatus, "unverified");
  assert.equal(formatVolume(unverified), "Unavailable (closure unverified)");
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
  assert.equal(
    formatSizeReadout([142.5, 86, 34.2]),
    "size 142.5 × 86 × 34.2 (file units, most likely mm)",
  );
  assert.equal(formatSizeReadout([NaN, 1, 2]), "");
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
    dimensions: [10, 20, 30],
    surfaceArea: 1900,
    volume: null,
    closureStatus: "open-shell",
    volumeUnavailableReason: "open shell",
  };

  // 1. DOM element renderer
  const doc = createMinimalDocument();
  const el = createInspectorElement(instance, { metrics: openMetrics }, doc);
  assert.ok(el.innerHTML.includes("Geometry"));
  assert.ok(el.innerHTML.includes("Vertices"));
  assert.ok(el.innerHTML.includes("Triangles"));
  assert.ok(el.innerHTML.includes("10.0 × 20.0 × 30.0 mm"));
  assert.ok(el.innerHTML.includes("1,900.0 mm²"));
  assert.ok(el.innerHTML.includes("Unavailable (open shell)"));

  // 2. Full AssemblyUI + AssemblyScene integration
  const scene = new AssemblyScene(null);
  const { vertices, triangles } = makeBoxMesh(2, 4, 6);
  scene.registerGeometry("Bracket", buildBufferGeometry(vertices, triangles), null, {
    vertex_count: 8,
    triangle_count: 12,
    mesh: { manifold: true, closed: true },
  });
  scene.addInstance(instance);

  const treeContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");
  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    inspectorContainer,
    scene,
  });
  ui.setAssembly({
    product_name: "Test.CATProduct",
    instances: [instance],
  });

  ui.selectInstance("Bracket.1");
  // Wait for async ensurePartMetrics to resolve and refresh the inspector
  await scene.ensurePartMetrics("Bracket");
  await new Promise((resolve) => setTimeout(resolve, 10));

  const rendered = inspectorContainer.innerHTML;
  assert.ok(rendered.includes("Geometry"), "inspector must render Geometry section");
  assert.ok(rendered.includes("2.0 × 4.0 × 6.0 mm"), "inspector must show dimensions");
  assert.ok(rendered.includes("88.0 mm²"), "inspector must show surface area");
  assert.ok(rendered.includes("48.0 mm³"), "inspector must show enclosed volume");

  scene.dispose();
});

test("geometry_metrics formatting and Instance Inspector convert dimensions, area, volume, and unit note across mm, cm, and in", () => {
  // 25.4 mm × 50.8 mm × 76.2 mm = 1 in × 2 in × 3 in
  // surface area = 2*(25.4*50.8 + 50.8*76.2 + 25.4*76.2) = 14,193.52 mm² = 22.0 in²
  // volume = 25.4 * 50.8 * 76.2 = 98,322.384 mm³ = 6.0 in³
  const dimsMm = [25.4, 50.8, 76.2];
  const areaMm2 = 2 * (25.4 * 50.8 + 50.8 * 76.2 + 25.4 * 76.2);
  const volMm3 = 25.4 * 50.8 * 76.2;
  const metrics = {
    vertexCount: 8,
    triangleCount: 12,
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
  assert.equal(formatArea(areaMm2, "in"), "22.0 in²");

  assert.equal(formatVolume(metrics, "cm"), "98.32 cm³");
  assert.equal(formatVolume(metrics, "in"), "6.0 in³");
  assert.equal(
    formatVolume({ volume: null, volumeUnavailableReason: "open shell" }, "in"),
    "Unavailable (open shell)",
  );

  assert.match(geometryUnitNote("mm"), /file units, most likely mm/);
  assert.match(geometryUnitNote("cm"), /converted from assumed mm/);
  assert.match(geometryUnitNote("in"), /converted from assumed mm/);

  const doc = createMinimalDocument();
  const el = createInspectorElement(
    {
      instance_name: "Block.1",
      part_number: "Block",
      placement_status: STATUS_PLACED,
      transform: [0, 0, 0, 1, 0, 0, 0],
    },
    { metrics, unit: "in" },
    doc,
  );
  assert.ok(el.innerHTML.includes("1.0 × 2.0 × 3.0 in"));
  assert.ok(el.innerHTML.includes("22.0 in²"));
  assert.ok(el.innerHTML.includes("6.0 in³"));
  assert.ok(el.innerHTML.includes("converted from assumed mm"));
});
