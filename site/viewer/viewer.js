/* The Phase 5 & Phase 6 viewer: a hand-written ES module over the WASM entries
   and the pinned three.js module. No bundler, no framework, no node_modules.

   Supports:
   - Part Mode (Phase 5): Single .CATPart drag-drop/upload, geometry mesh,
     curve overlay, sanity gate, schema-v1 metadata panel.
   - Assembly Mode (Phase 6): Multi-file, .CATProduct, or .zip upload,
     Virtual File Catalog, 3D spatial scene graph with R_X(-pi/2) basis,
     geometry instancing pool, hierarchical instance tree with the 4
     canonical badges (Placed, Identity, Unresolved, Undecodable),
     interactive instance inspector, and exploded view slider.
*/

import * as THREE from "./three.module.min.js";
import init, { decode_export, decode_inspect, decode_product_structure } from "./pkg/port.js";
import { CHECK_EMPTY_MESH, MAX_DEGENERATE_TRIANGLES, qualityBadges, scoreExport } from "./gate.js";
import {
  VIEW_NAMES,
  computeComponents,
  createCadOrbit,
  reorderByComponents,
} from "./cadviews.js";
import { VirtualFileCatalog } from "./catalog.js";
import { ingestFiles, isZipFile } from "./ingest.js";
import {
  buildS42FlatManifest,
  isS42Catalog,
  S42_RENDERED_PART_COUNT,
} from "./submarine.js";
import {
  AssemblyScene,
  firstVisibleHit,
  STATUS_PLACED,
  STATUS_IDENTITY,
  STATUS_UNRESOLVED,
  STATUS_UNDECODABLE,
  buildBufferGeometry,
} from "./assembly_scene.js";
import { AssemblyUI } from "./assembly_ui.js";
import {
  PARALLEL_TOLERANCE_DEG,
  computeDistance,
  computeFaceAngle,
  computeParallelClearance,
  formatMeasurementRow,
  formatSizeReadout,
  measurePrompt,
  normalizeUnit,
  unitAssumptionNote,
  worldFaceNormal,
} from "./measure.js";

const els = {
  drop: document.getElementById("drop"),
  input: document.getElementById("file-input"),
  s42FolderInput: document.getElementById("s42-folder-input"),
  s42FolderButton: document.getElementById("s42-folder-button"),
  assemblyViewNote: document.getElementById("assembly-view-note"),
  status: document.getElementById("status"),
  canvas: document.getElementById("scene"),
  errorPanel: document.getElementById("error-panel"),
  errorClass: document.getElementById("error-class"),
  errorDetail: document.getElementById("error-detail"),
  gate: document.getElementById("gate"),
  gatePanel: document.getElementById("gate-panel"),
  featurePanel: document.getElementById("feature-panel"),
  featureTree: document.getElementById("feature-tree"),
  featureDetail: document.getElementById("feature-detail"),
  bodiesPanel: document.getElementById("bodies-panel"),
  bodiesList: document.getElementById("bodies-list"),
  meta: document.getElementById("meta"),
  metaPanel: document.getElementById("meta-panel"),
  displayLabel: document.getElementById("display-label"),
  qualityBadge: document.getElementById("quality-badge"),
  displayLabelText: document.getElementById("display-label-text"),
  curvesBtn: document.getElementById("curve-toggle"),
  wireBtn: document.getElementById("wire-toggle"),
  edgesBtn: document.getElementById("edges-toggle"),
  shadingBtn: document.getElementById("shading-toggle"),
  materialBtn: document.getElementById("material-toggle"),
  downloadBtn: document.getElementById("download-stl"),
  sizeReadout: document.getElementById("size-readout"),
  viewButtons: {
    iso: document.getElementById("view-iso"),
    front: document.getElementById("view-front"),
    top: document.getElementById("view-top"),
    right: document.getElementById("view-right"),
  },
  curveState: document.getElementById("curve-state"),
  assemblyPanel: document.getElementById("assembly-panel"),
  inspectorPanel: document.getElementById("inspector-panel"),
  assemblyTreeContainer: document.getElementById("assembly-tree-container"),
  assemblySummaryBar: document.getElementById("assembly-summary-bar"),
  assemblySwitcherContainer: document.getElementById("assembly-switcher-container"),
  instanceInspector: document.getElementById("instance-inspector"),
  explodedToolbar: document.getElementById("exploded-view-toolbar"),
};

/* ---- three.js scaffolding (created once) ---- */

// A browser with WebGL turned off (or a headless one without a GPU) cannot
// draw: say so on the page instead of staying at "loading the decoder…".
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas: els.canvas, antialias: true });
} catch (err) {
  els.status.textContent = "This browser cannot draw 3D: WebGL is turned off or not available.";
  els.errorPanel.hidden = false;
  els.errorClass.textContent = "webgl-unavailable";
  els.errorDetail.textContent = String(err && err.message ? err.message : err);
  const next = document.getElementById("error-next");
  if (next) next.textContent = "Turn on hardware acceleration in the browser's settings, or open this page in another browser.";
  throw err;
}
renderer.setClearColor(0x111214); // Portal near-black, as the site's code panels
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(50, 1, 0.01, 1e7);
scene.add(new THREE.HemisphereLight(0xcfe6ff, 0x202a3c, 1.5));
// The key light rides the camera (CATIA's view-relative lamp): the
// visible side stays lit and orbiting never turns a face black. The
// camera joins the scene so the light's target updates its matrices.
scene.add(camera);
const key = new THREE.DirectionalLight(0xffffff, 1.8);
key.position.set(1, 2, 1.5);
camera.add(key);
camera.add(key.target);
// The W22 pose-based controller (site/viewer/cadviews.js): same drag/
// wheel grammar as orbit.js plus the standard CAD-view presets.
const orbit = createCadOrbit(camera, els.canvas);

let meshObject = null;
let curveGroup = null;
let displayGroup = null;
let solidMaterial = null;
let showCurves = false;
let showWireframe = false;
let showEdges = true; // CATIA-style crease edges: on by default
let showEvenShading = false;
const CREASE_ANGLE_DEG = 28;
const MATERIAL_PRESETS = {
  native: { color: 0xd2d2ff, metalness: 0.1, roughness: 0.65 },
  "cad-gray": { color: 0xb4b4b4, metalness: 0.0, roughness: 0.8 },
};
let materialPreset = "native";
let hasNativeTriColors = false; // the last build carried per-triangle CATIA colors
let edgesObject = null;
let bodiesComponents = null; // null while not measured / < 2 components
let bodiesEpoch = 0; // guards the async body labeling across reloads
let sceneBounds = null; // { center, radius } — the loaded model's fit bounds

/* ---- Assembly Subsystems (Phase 6) ---- */

const assemblyScene = new AssemblyScene(scene, {
  defaultMaterial: null,
  applyRootBasis: true,
});

let activeCatalog = null;

const assemblyUI = new AssemblyUI({
  document: window.document,
  treeContainer: els.assemblyTreeContainer,
  summaryContainer: els.assemblySummaryBar,
  inspectorContainer: els.instanceInspector,
  switcherContainer: els.assemblySwitcherContainer,
  toolbarContainer: els.explodedToolbar,
  scene: assemblyScene,
  onExplodeChange: (scale) => {
    assemblyScene.setExplodedScale(scale);
  },
  onSelectInstance: (rec) => {
    if (rec && rec.instance_name) {
      assemblyScene.frameInstance(rec.instance_name, orbit);
    }
  },
  onToggleVisibility: (id, vis) => {
    assemblyScene.setInstanceVisibility(id, vis);
  },
  onIsolateInstance: (id, iso) => {
    assemblyScene.isolateInstance(id, iso);
  },
  onSwitchProduct: async (cand) => {
    if (!activeCatalog || !cand) return;
    const catalog = activeCatalog;
    try {
      await loadAssemblyFromCatalog(catalog, cand.name);
    } catch (err) {
      clearScene();
      viewerState.status = "failed";
      viewerState.error = {
        error_class: (err && err.error_class) || "assembly-load-error",
        detail: (err && err.detail) || String(err),
      };
      showError(viewerState.error.error_class, viewerState.error.detail);
      setStatus(`Failed to load product ${cand.name}`);
      // clearScene() removed the switcher: put it back so another can be chosen.
      assemblyUI.setProductList(catalog.getProducts(), cand.name);
      publishState();
    }
  },
});

function resize() {
  const rect = els.canvas.getBoundingClientRect();
  const w = Math.max(rect.width, 1);
  const h = Math.max(rect.height, 1);
  renderer.setSize(w, h, false);
  renderer.setPixelRatio(window.devicePixelRatio);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  orbit.update();
}
window.addEventListener("resize", resize);

/* The render loop (orbit + toggles re-render on the next frame). */
function tick() {
  renderer.render(scene, camera);
  requestAnimationFrame(tick);
}
requestAnimationFrame(tick);

function setUIMode(mode) {
  orbit.setMode(mode);
  if (mode === "assembly") {
    if (els.assemblyPanel) els.assemblyPanel.hidden = false;
    if (els.inspectorPanel) els.inspectorPanel.hidden = false;
    if (els.explodedToolbar) els.explodedToolbar.hidden = false;
    if (els.gatePanel) els.gatePanel.hidden = true;
    if (els.featurePanel) els.featurePanel.hidden = true;
    if (els.metaPanel) els.metaPanel.hidden = true;
    viewerState.mode = "assembly";
  } else {
    if (els.assemblyPanel) els.assemblyPanel.hidden = true;
    if (els.inspectorPanel) els.inspectorPanel.hidden = true;
    if (els.explodedToolbar) els.explodedToolbar.hidden = true;
    if (els.gatePanel) els.gatePanel.hidden = false;
    if (els.featurePanel) els.featurePanel.hidden = false;
    if (els.metaPanel) els.metaPanel.hidden = false;
    viewerState.mode = "part";
  }
}

function clearScene() {
  setExport(null);
  for (const obj of [meshObject, edgesObject, curveGroup, displayGroup]) {
    if (!obj) continue;
    scene.remove(obj);
    obj.traverse((child) => {
      if (child.geometry) child.geometry.dispose();
      if (child.material) child.material.dispose();
    });
  }
  meshObject = null;
  edgesObject = null;
  curveGroup = null;
  displayGroup = null;
  bodiesComponents = null;
  sceneBounds = null;
  bodiesEpoch += 1;
  assemblyScene.clear();
  if (assemblyUI) assemblyUI.clear();
  if (els.bodiesPanel) {
    els.bodiesPanel.hidden = true;
    els.bodiesList.innerHTML = "";
  }
  if (els.featureDetail) {
    els.featureDetail.hidden = true;
    els.featureDetail.textContent = "";
  }
  if (els.assemblyViewNote) els.assemblyViewNote.hidden = true;
  if (typeof clearMeasure === "function") clearMeasure();
  shareSource = null;
}

function disposeMesh() {
  clearScene();
}

/* ---- rendering the decoded result (Part Mode) ---- */

/**
 * Split vertex normals at sharp creases (> creaseDeg) while keeping smooth
 * shading across curved CAD surfaces (cylinders, fillets, bodywork).
 * Optionally attaches per-triangle native CATIA RGB colors (Uint8Array, 3 B/tri).
 */
function buildCreaseGeometry(vertices, triangles, creaseDeg = CREASE_ANGLE_DEG, triColors = null) {
  const triCount = (triangles.length / 3) | 0;
  if (triCount === 0) {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(vertices, 3));
    g.setIndex(new THREE.BufferAttribute(triangles, 1));
    return g;
  }
  const useColors = !!(triColors && triColors.length >= triCount * 3);
  const cosLimit = Math.cos((creaseDeg * Math.PI) / 180);
  const faceNx = new Float32Array(triCount);
  const faceNy = new Float32Array(triCount);
  const faceNz = new Float32Array(triCount);
  const faceArea = new Float32Array(triCount);

  const edgeMap = new Map();
  const vCount = (vertices.length / 3) | 0;
  for (let t = 0; t < triCount; t++) {
    const a = triangles[3 * t], b = triangles[3 * t + 1], c = triangles[3 * t + 2];
    const ax = vertices[3 * a], ay = vertices[3 * a + 1], az = vertices[3 * a + 2];
    const ux = vertices[3 * b] - ax, uy = vertices[3 * b + 1] - ay, uz = vertices[3 * b + 2] - az;
    const vx = vertices[3 * c] - ax, vy = vertices[3 * c + 1] - ay, vz = vertices[3 * c + 2] - az;
    const nx = uy * vz - uz * vy;
    const ny = uz * vx - ux * vz;
    const nz = ux * vy - uy * vx;
    const len = Math.hypot(nx, ny, nz);
    if (len > 1e-12) {
      faceNx[t] = nx / len;
      faceNy[t] = ny / len;
      faceNz[t] = nz / len;
      faceArea[t] = 0.5 * len;
    }
    const pairs = [[a, b], [b, c], [c, a]];
    for (let p = 0; p < 3; p++) {
      const u = pairs[p][0] < pairs[p][1] ? pairs[p][0] : pairs[p][1];
      const v = pairs[p][0] < pairs[p][1] ? pairs[p][1] : pairs[p][0];
      const key = u * vCount + v;
      const prev = edgeMap.get(key);
      if (prev === undefined) {
        edgeMap.set(key, t);
      } else if (prev >= 0) {
        edgeMap.set(key, -(prev * triCount + t + 1));
      } else {
        edgeMap.set(key, -Number.MAX_SAFE_INTEGER);
      }
    }
  }

  const parent = new Int32Array(triCount);
  for (let t = 0; t < triCount; t++) parent[t] = t;
  const find = (x) => {
    while (parent[x] !== x) {
      parent[x] = parent[parent[x]];
      x = parent[x];
    }
    return x;
  };
  for (const val of edgeMap.values()) {
    if (val < 0 && val > -Number.MAX_SAFE_INTEGER) {
      const code = -val - 1;
      const t0 = Math.floor(code / triCount);
      const t1 = code - t0 * triCount;
      const dot = faceNx[t0] * faceNx[t1] + faceNy[t0] * faceNy[t1] + faceNz[t0] * faceNz[t1];
      if (dot >= cosLimit) {
        const r0 = find(t0), r1 = find(t1);
        if (r0 !== r1) parent[r1] = r0;
      }
    }
  }

  const slotMap = new Map();
  const outPos = [];
  const outNx = [];
  const outNy = [];
  const outNz = [];
  const outCol = useColors ? [] : null;
  const outIdx = new Uint32Array(triangles.length);
  for (let t = 0; t < triCount; t++) {
    const grp = find(t);
    const w = faceArea[t] || 1e-6;
    const wx = faceNx[t] * w, wy = faceNy[t] * w, wz = faceNz[t] * w;
    const cTag = useColors
      ? `${triColors[3 * t]},${triColors[3 * t + 1]},${triColors[3 * t + 2]}`
      : "";
    for (let k = 0; k < 3; k++) {
      const vi = triangles[3 * t + k];
      const skey = useColors ? `${vi}:${grp}:${cTag}` : `${vi}:${grp}`;
      let slot = slotMap.get(skey);
      if (slot === undefined) {
        slot = outNx.length;
        slotMap.set(skey, slot);
        outPos.push(vertices[3 * vi], vertices[3 * vi + 1], vertices[3 * vi + 2]);
        outNx.push(wx);
        outNy.push(wy);
        outNz.push(wz);
        if (useColors) {
          outCol.push(
            triColors[3 * t] / 255,
            triColors[3 * t + 1] / 255,
            triColors[3 * t + 2] / 255,
          );
        }
      } else {
        outNx[slot] += wx;
        outNy[slot] += wy;
        outNz[slot] += wz;
      }
      outIdx[3 * t + k] = slot;
    }
  }
  const outNorm = new Float32Array(outNx.length * 3);
  for (let i = 0; i < outNx.length; i++) {
    const len = Math.hypot(outNx[i], outNy[i], outNz[i]) || 1;
    outNorm[3 * i] = outNx[i] / len;
    outNorm[3 * i + 1] = outNy[i] / len;
    outNorm[3 * i + 2] = outNz[i] / len;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(outPos), 3));
  g.setAttribute("normal", new THREE.BufferAttribute(outNorm, 3));
  if (useColors) {
    g.setAttribute("color", new THREE.BufferAttribute(new Float32Array(outCol), 3));
  }
  g.setIndex(new THREE.BufferAttribute(outIdx, 1));
  return g;
}

/* A read-only readout of what was actually uploaded (honesty audit
   2026-11-29): the crease-split vertex count, whether the native colors
   are on, the distinct rendered RGB triples in first-use order, and the
   overlay's edge count — so the acceptance can check the 28 degree law
   and the native colors on the rendered buffers, not on the decode. */
function publishRenderReadout(geometry, edgesGeometry, useVertColors) {
  const color = geometry.getAttribute("color");
  const colors = [];
  if (color) {
    const seen = new Set();
    for (let i = 0; i < color.count; i++) {
      const key = [color.getX(i), color.getY(i), color.getZ(i)]
        .map((v) => Math.round(v * 255))
        .join(",");
      if (!seen.has(key)) {
        seen.add(key);
        colors.push(key);
      }
    }
  }
  viewerState.render = {
    renderVertexCount: geometry.getAttribute("position").count,
    nativeColors: hasNativeTriColors,
    vertexColors: useVertColors,
    colors,
    creaseEdgeCount: edgesGeometry.getAttribute("position").count / 2,
  };
}

function buildMesh(vertices, triangles, triColors = null) {
  const geometry = buildCreaseGeometry(vertices, triangles, CREASE_ANGLE_DEG, triColors);
  hasNativeTriColors = !!geometry.getAttribute("color");
  const preset = MATERIAL_PRESETS[materialPreset] || MATERIAL_PRESETS.native;
  const useVertColors = hasNativeTriColors && materialPreset === "native";
  solidMaterial = new THREE.MeshStandardMaterial({
    color: useVertColors ? 0xffffff : preset.color,
    vertexColors: useVertColors,
    metalness: preset.metalness,
    roughness: preset.roughness,
    wireframe: showWireframe,
    flatShading: showEvenShading,
    side: THREE.DoubleSide, // open shells are legitimate (G3 F6)
  });
  // A Group holding the surface mesh(es): one mesh when the Bodies
  // labeling is pending or finds a single visual component, one mesh
  // per component once a multi-component labeling lands (each with its
  // own draw range over the shared attributes — no duplicated data).
  meshObject = new THREE.Group();
  const surface = new THREE.Mesh(geometry, solidMaterial);
  surface.name = "surface";
  meshObject.add(surface);
  scene.add(meshObject);

  // The CATIA-style crease-edge overlay (2026-11-21): dark subtle lines
  // along face pairs meeting past 25 degrees (EdgesGeometry's threshold
  // angle), on by default next to the Wireframe toggle. A sibling
  // object, not a child: the mesh's DoubleSide shading is untouched and
  // the overlay disposes with the file's scene (clearScene). Hidden
  // while a Bodies component is toggled off (the overlay has no
  // per-component ranges; it comes back at full visibility).
  const edgesGeometry = new THREE.EdgesGeometry(geometry, CREASE_ANGLE_DEG);
  edgesObject = new THREE.LineSegments(
    edgesGeometry,
    new THREE.LineBasicMaterial({
      color: 0x1c1d20,
      transparent: true,
      opacity: 0.85,
    }),
  );
  edgesObject.visible = showEdges;
  publishRenderReadout(geometry, edgesGeometry, useVertColors);
  scene.add(edgesObject);

  // Frame the bounding sphere the summary reports (already the pool's
  // extents; the Float32Array coordinates are the same values) — and
  // settle into the CATIA isometric view, the CAD default.
  geometry.computeBoundingSphere();
  const sphere = geometry.boundingSphere;
  sceneBounds = {
    center: sphere.center.clone(),
    radius: Math.max(sphere.radius, 1e-6),
  };
  orbit.setPreset("iso", {
    center: sceneBounds.center,
    radius: sceneBounds.radius,
  });
  labelBodies(geometry, (vertices.length / 3) | 0, triangles);
}

/* ---- Bodies (w22, 2026-11-22) ----
   The visual components of the decoded mesh, computed client-side
   (site/viewer/cadviews.js computeComponents: union-find over the
   shared VERTEX indices, chunked so a Dodge-scale mesh never blocks
   the main thread). One visual component renders as the ordinary
   single mesh — nothing changes; N >= 2 components re-render as one
   mesh per component (per-geometry draw ranges over the SAME position
   and normal attributes — the exported mesh data is untouched, this
   is a viewer-side grouping). The panel says what this is and is not:
   a visual grouping by shared vertices, never a decoded CATIA body
   boundary — the export contract carries one merged pool and the
   parser is out of reach for the viewer. */

async function labelBodies(geometry, weldedVertCount, weldedIndices) {
  const epoch = ++bodiesEpoch;
  const indexAttr = geometry.getIndex();
  const position = geometry.getAttribute("position");
  viewerState.bodies = { count: 1, components: [], allVisible: true, measuring: true };
  renderBodiesPanel();
  const result = await computeComponents(weldedVertCount || position.count, weldedIndices || indexAttr.array);
  if (epoch !== bodiesEpoch || !meshObject) return; // a newer load took over
  if (result.count >= 2) {
    const surface = meshObject.children.find((child) => child.name === "surface");
    const { index, ranges } = reorderByComponents(indexAttr.array, result.labels, result.count);
    const positionAttr = surface.geometry.getAttribute("position");
    const normalAttr = surface.geometry.getAttribute("normal");
    const colorAttr = surface.geometry.getAttribute("color");
    meshObject.remove(surface);
    surface.geometry.dispose(); // the shared attributes re-upload once, then reuse
    bodiesComponents = ranges.map((range, k) => {
      const compGeometry = new THREE.BufferGeometry();
      compGeometry.setAttribute("position", positionAttr);
      compGeometry.setAttribute("normal", normalAttr);
      if (colorAttr) compGeometry.setAttribute("color", colorAttr);
      compGeometry.setIndex(
        new THREE.BufferAttribute(index.subarray(range.start, range.start + range.count), 1),
      );
      compGeometry.setDrawRange(0, range.count);
      const mesh = new THREE.Mesh(compGeometry, solidMaterial);
      mesh.name = `body-${k}`;
      mesh.visible = true;
      meshObject.add(mesh);
      return { mesh, triangles: range.triangles, visible: true };
    });
    refreshEdgesVisibility();
  }
  viewerState.bodies = {
    count: result.count,
    components: (bodiesComponents || []).map((comp) => ({
      triangles: comp.triangles,
      visible: comp.visible,
    })),
    allVisible: true,
    measuring: false,
  };
  renderBodiesPanel();
  publishState();
}

function refreshEdgesVisibility() {
  if (!edgesObject) return;
  const allVisible = !bodiesComponents || bodiesComponents.every((comp) => comp.visible);
  edgesObject.visible = showEdges && allVisible;
}

function renderBodiesPanel() {
  if (!els.bodiesPanel || !els.bodiesList) return;
  const state = viewerState.bodies;
  if (!state || (!state.measuring && (!state.components || state.count < 2))) {
    els.bodiesPanel.hidden = true;
    els.bodiesList.innerHTML = "";
    return;
  }
  els.bodiesPanel.hidden = false;
  if (state.measuring) {
    // Only reachable while the chunked labeling is still yielding
    // across frames (a Dodge-scale mesh): tiny meshes finish inside
    // the same task, before the next paint.
    els.bodiesList.innerHTML = `<p class="dim">measuring visual components…</p>`;
    return;
  }
  const rows = bodiesComponents
    .map(
      (comp, k) =>
        `<div class="body-row${comp.visible ? "" : " body-hidden"}">` +
        `<button type="button" class="body-toggle" data-body="${k}" aria-pressed="${comp.visible ? "true" : "false"}">${comp.visible ? "visible" : "hidden"}</button>` +
        `<span class="body-name">Component ${k + 1}</span>` +
        `<span class="dim">${comp.triangles.toLocaleString("en")} tri</span>` +
        `</div>`,
    )
    .join("");
  els.bodiesList.innerHTML =
    `${rows}` +
    (state.allVisible
      ? ""
      : `<button type="button" id="bodies-show-all" class="bodies-show-all">Show all</button>`);
}

/* The no-surface display fallback (2026-11-19): a part with zero
   triangles but decoded carriers is drawn as it was decoded — a point
   cloud and the law-pinned curve segments — never as a surface. The
   label element says so; the gate panel still records empty-mesh. */
function buildDisplayCarriers(points, curveSegments) {
  displayGroup = new THREE.Group();
  const positions = new THREE.BufferAttribute(points, 3);
  if (points.length > 0) {
    const cloudGeometry = new THREE.BufferGeometry();
    cloudGeometry.setAttribute("position", positions);
    const cloud = new THREE.Points(
      cloudGeometry,
      new THREE.PointsMaterial({
        color: 0xffc857,
        size: 4,
        sizeAttenuation: false, // pixel size: visible at any model scale
      }),
    );
    displayGroup.add(cloud);
  }
  if (curveSegments.length > 0 && points.length > 0) {
    const segmentGeometry = new THREE.BufferGeometry();
    segmentGeometry.setAttribute(
      "position",
      new THREE.BufferAttribute(points, 3),
    );
    segmentGeometry.setIndex(new THREE.BufferAttribute(curveSegments, 1));
    displayGroup.add(
      new THREE.LineSegments(
        segmentGeometry,
        new THREE.LineBasicMaterial({ color: 0x9fe3d6 }),
      ),
    );
  }
  scene.add(displayGroup);

  const box = new THREE.Box3().setFromBufferAttribute(positions);
  const sphere = box.getBoundingSphere(new THREE.Sphere());
  sceneBounds = {
    center: sphere.center.clone(),
    radius: Math.max(sphere.radius, 1e-6),
  };
  orbit.setPreset("iso", {
    center: sceneBounds.center,
    radius: sceneBounds.radius,
  });
}

function setDisplayLabel(label) {
  if (!els.displayLabel) return;
  els.displayLabel.hidden = !label;
  if (els.displayLabelText) els.displayLabelText.textContent = label || "";
}

function buildCurves(curves) {
  curveGroup = new THREE.Group();
  const material = new THREE.LineBasicMaterial({ color: 0x9fe3d6 });
  for (const loop of curves) {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(loop, 3));
    curveGroup.add(new THREE.Line(geometry, material.clone()));
  }
  curveGroup.visible = showCurves;
  scene.add(curveGroup);
}

/* ---- panels ---- */

function setStatus(text) {
  els.status.textContent = text;
}

/* ---- Download and size (the part shown, as a mesh) ----
   The download is the same triangles the canvas draws, written as binary
   STL in the browser: nothing is uploaded. Coordinates are written as the
   file stores them; the format records no unit (payload-blocks §5.3), and
   on the measured corpus they read as millimetres (geometry.md GE-P4). */
var lastExport = null; // var: clearScene may run before this line

function stlBytes(vertices, triangles) {
  const n = (triangles.length / 3) | 0;
  const buf = new ArrayBuffer(84 + n * 50);
  const view = new DataView(buf);
  const head = "CARDIS mesh export";
  for (let i = 0; i < head.length; i++) view.setUint8(i, head.charCodeAt(i));
  view.setUint32(80, n, true);
  let o = 84;
  for (let t = 0; t < n; t++) {
    const p = [0, 1, 2].map((k) => {
      const v = triangles[3 * t + k] * 3;
      return [vertices[v], vertices[v + 1], vertices[v + 2]];
    });
    const ux = p[1][0] - p[0][0], uy = p[1][1] - p[0][1], uz = p[1][2] - p[0][2];
    const vx = p[2][0] - p[0][0], vy = p[2][1] - p[0][1], vz = p[2][2] - p[0][2];
    let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    const len = Math.hypot(nx, ny, nz) || 1;
    nx /= len; ny /= len; nz /= len;
    for (const c of [nx, ny, nz, ...p[0], ...p[1], ...p[2]]) {
      view.setFloat32(o, c, true);
      o += 4;
    }
    view.setUint16(o, 0, true);
    o += 2;
  }
  return new Uint8Array(buf);
}

var measureUnit = "mm";

function updateSizeReadout() {
  if (!els.sizeReadout) return;
  const b = lastExport && lastExport.bbox;
  els.sizeReadout.textContent = b ? formatSizeReadout(b, measureUnit) : "";
}

function setExport(next) {
  lastExport = next;
  if (els.downloadBtn) els.downloadBtn.disabled = !next;
  updateSizeReadout();
}

if (els.downloadBtn) {
  els.downloadBtn.addEventListener("click", () => {
    if (!lastExport) return;
    const blob = new Blob([stlBytes(lastExport.vertices, lastExport.triangles)], { type: "model/stl" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = lastExport.name.replace(/\.[^.]+$/, "") + ".stl";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });
}

function fmtBbox(bbox) {
  if (!bbox) return "null";
  const f = (v) => {
    // Shortest round-trip-ish rendering; finite by the gate's law.
    return String(Number(v.toPrecision(8)));
  };
  return (
    "min [" +
    bbox.min.map(f).join(", ") +
    "]  max [" +
    bbox.max.map(f).join(", ") +
    "]"
  );
}

function renderGate(summary) {
  const record = scoreExport(summary);
  const badge = record.status === "pass" ? "pill good" : "pill bad";
  const failed = record.failed_check
    ? `<div class="kv"><span>failed check</span><code>${record.failed_check}</code></div>`
    : "";
  const warnings = (summary.warnings || [])
    .map((w) => `<li><code>${esc(w.class)}</code> — ${esc(w.detail)}</li>`)
    .join("");
  els.gate.innerHTML = `
    <div class="gate-head"><span class="${badge}">${record.status}</span>
      <span class="dim">the §3.4 gate — the _score_export mirror</span></div>
    ${failed}
    <div class="kv"><span>vertices</span><code>${record.vertex_count}</code></div>
    <div class="kv"><span>triangles</span><code>${record.triangle_count}</code></div>
    <div class="kv"><span>degenerate</span><code>${record.degenerate_triangle_count}</code> <span class="dim">(max ${MAX_DEGENERATE_TRIANGLES})</span></div>
    <div class="kv"><span>bounding box</span><code>${fmtBbox(record.bounding_box)}</code></div>
    ${warnings ? `<div class="kv"><span>warnings</span></div><ul class="warns">${warnings}</ul>` : ""}
  `;
  return record;
}

/* ---- Quality badge (honesty audit 2026-11-29) ----
   The sanity gate only checks for a non-empty manifold mesh; the summary's
   `quality` block names what this export did not export or inferred. Shown
   on screen next to the canvas so a pass is never read as "complete". */
function renderQualityBadge(summary) {
  if (!els.qualityBadge) return;
  const badges = summary ? qualityBadges(summary.quality) : [];
  els.qualityBadge.hidden = badges.length === 0;
  els.qualityBadge.innerHTML = badges.length
    ? badges.map((b) => `<span class="q ${b.kind}" title="${esc(b.title)}">${esc(b.text)}</span>`).join("") +
      `<span class="q-note">the sanity gate passes on any non-empty manifold mesh — this export is not complete</span>`
    : "";
}

function clearGate() {
  renderQualityBadge(null);
  if (els.gate) {
    els.gate.innerHTML = `<p class="dim">no export — the decode failed (see the classified error)</p>`;
  }
}

/* ---- Feature / Spec Tree (w4, 2026-11-22) ----
   The part's parametric records, named from the writer's length-framed
   feature-type names: a length byte L (4..40) followed by exactly L-1
   ASCII bytes whose FULL text matches a pinned PartDesign/GSD type with
   an optional instance suffix (.N / N) — the measured framing
   00 07 "Sketch", 05 "Pad1", 09 "Sketch.1", 0b "EdgeFillet"
   (docs/evidence/2026-11-22-feature-tree.md).  The same vocabulary and
   framing the Python reference scans (catpart.geometry.display
   .scan_feature_tree) and the summary's additive feature_tree block
   carries; the client-side scan here covers the parts whose export
   classified-failed (no summary is emitted for them), so the tree is
   still on screen — labeled feature-tree-only, never geometry. */

const FEATURE_TYPES = [
  "Axis", "Boundary", "Chamfer", "Circle", "Curve", "EdgeFillet", "Hole",
  "Line", "Mirror", "Offset", "Pad", "Pattern", "Plane", "Point", "Pocket",
  "Rib", "Sketch",
];

function featureTypeOf(name) {
  for (const typ of FEATURE_TYPES) {
    if (!name.startsWith(typ)) continue;
    const rest = name.slice(typ.length);
    const digits = rest.startsWith(".")
      ? rest.slice(1)
      : rest;
    const ok = rest.startsWith(".")
      ? digits.length > 0 && /^\d+$/.test(digits)
      : rest.length === 0 || /^\d+$/.test(rest);
    if (ok) return typ;
  }
  return null;
}

function scanFeatureTree(bytes) {
  const containers = { catprtcont: countToken(bytes, "CATPrtCont") };
  const order = [];
  const counts = new Map();
  const offsets = new Map();
  let total = 0;
  for (let i = 0; i + 4 <= bytes.length; i++) {
    const length = bytes[i];
    if (length < 4 || length > 40 || i + length > bytes.length) continue;
    // the maximal [A-Za-z0-9_.] run (the twin's candidate regex), capped
    // at 39 characters, validated against the length byte's promise
    let run = 0;
    const cap = Math.min(bytes.length - (i + 1), 39);
    while (
      run < cap &&
      isNameByte(bytes[i + 1 + run])
    ) run++;
    if (run < 3 || run !== length - 1) continue;
    let text = "";
    for (let k = 0; k < run; k++) text += String.fromCharCode(bytes[i + 1 + k]);
    const typ = featureTypeOf(text);
    if (!typ) continue;
    total++;
    counts.set(typ, (counts.get(typ) || 0) + 1);
    if (!offsets.has(typ)) {
      offsets.set(typ, i + 1);
      order.push(typ);
    }
  }
  return {
    containers,
    features: order.map((typ) => ({
      type: typ,
      count: counts.get(typ),
      first_offset: offsets.get(typ),
    })),
    feature_names: total,
  };
}

function isNameByte(b) {
  return (
    (b >= 0x41 && b <= 0x5a) ||
    (b >= 0x61 && b <= 0x7a) ||
    (b >= 0x30 && b <= 0x39) ||
    b === 0x5f ||
    b === 0x2e
  );
}

function countToken(bytes, token) {
  let count = 0;
  for (let i = 0; i + token.length <= bytes.length; i++) {
    let hit = true;
    for (let k = 0; k < token.length; k++) {
      if (bytes[i + k] !== token.charCodeAt(k)) {
        hit = false;
        break;
      }
    }
    if (hit) count++;
  }
  return count;
}

function renderFeatureTree(tree, hasGeometry) {
  if (!els.featurePanel || !els.featureTree) return;
  if (!tree || (!tree.containers.catprtcont && tree.features.length === 0)) {
    els.featurePanel.hidden = true;
    return;
  }
  els.featurePanel.hidden = false;
  // The feature rows are buttons: clicking one highlights it and shows
  // where its framed records live in the file (the only per-feature
  // data the census carries — the offset, the count). A selection is
  // a highlight of the OPERATION's name census, never a geometry claim.
  const rows = tree.features
    .map(
      (feature) =>
        `<li><button type="button" class="feature-row" data-type="${esc(feature.type)}" ` +
        `data-count="${feature.count}" data-offset="${feature.first_offset}" aria-pressed="false">` +
        `<span class="feature-type">${esc(feature.type)}</span>` +
        `<span class="feature-count">${feature.count}</span></button></li>`,
    )
    .join("");
  const badge = hasGeometry
    ? ""
    : `<span class="feature-badge">no-geometry</span>`;
  els.featureTree.innerHTML = `
    <div class="feature-head">
      <span class="feature-kind">feature-tree-only</span>${badge}
    </div>
    <ul class="feature-list">
      <li class="feature-row feature-container">
        <span class="feature-type">CATPrtCont</span>
        <span class="feature-count">${tree.containers.catprtcont}</span>
      </li>
      ${rows || `<li class="feature-row dim"><span class="feature-type">no framed feature name</span></li>`}
    </ul>
    <p class="feature-note dim">${tree.feature_names} framed feature-name record(s), byte order —
    a name census of the parametric records, never a surface and never
    counted as geometry.</p>
  `;
}

/* The feature-row click: toggle the highlight, render the record's
   location detail (byte offset in hex + decimal). */
function onFeatureRowClick(button) {
  const wasSelected = button.classList.contains("selected");
  for (const row of els.featureTree.querySelectorAll("button.feature-row.selected")) {
    row.classList.remove("selected");
    row.setAttribute("aria-pressed", "false");
  }
  if (wasSelected) {
    viewerState.featureSelection = null;
    if (els.featureDetail) {
      els.featureDetail.hidden = true;
      els.featureDetail.textContent = "";
    }
    return;
  }
  button.classList.add("selected");
  button.setAttribute("aria-pressed", "true");
  const type = button.dataset.type;
  const count = Number(button.dataset.count);
  const offset = Number(button.dataset.offset);
  viewerState.featureSelection = { type, count, firstOffset: offset };
  if (els.featureDetail) {
    els.featureDetail.hidden = false;
    els.featureDetail.textContent =
      `${type}: ${count} framed record(s) — first at byte ${offset} ` +
      `(0x${offset.toString(16).toUpperCase()}). A name census location, never geometry.`;
  }
}

function clearFeatureTree() {
  if (!els.featurePanel || !els.featureTree) return;
  els.featurePanel.hidden = true;
  els.featureTree.innerHTML = "";
  viewerState.featureSelection = null;
  if (els.featureDetail) {
    els.featureDetail.hidden = true;
    els.featureDetail.textContent = "";
  }
}

function esc(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function renderMeta(doc) {
  if (!els.meta) return;
  const containers = (doc.containers || [])
    .map(
      (c) =>
        `<tr><td>${esc(c.name)}</td><td>${esc(c.parent_name)}</td><td>${c.index}</td></tr>`,
    )
    .join("");
  const trailer = doc.trailer
    ? `A=${doc.trailer.a} G=${doc.trailer.tail_region_length}`
    : "null";
  els.meta.innerHTML = `
    <div class="kv"><span>schema</span><code>v${doc.schema_version}</code></div>
    <div class="kv"><span>document name</span><code>${doc.document_name ? esc(doc.document_name) : "—"}</code></div>
    <div class="kv"><span>detected version</span><code>${esc(doc.detected_version)}</code></div>
    <div class="kv"><span>kind</span><code>${esc(doc.kind)}</code></div>
    <div class="kv"><span>file size</span><code>${doc.file_size.toLocaleString("en")} B</code></div>
    <div class="kv"><span>magic</span><code>${esc(doc.magic)}</code></div>
    <div class="kv"><span>trailer</span><code>${esc(trailer)}</code></div>
    <div class="kv"><span>containers (${(doc.containers || []).length})</span></div>
    ${containers ? `<table class="ctable"><tr><th>name</th><th>parent</th><th>idx</th></tr>${containers}</table>` : "—"}
  `;
}

/* What a visitor can try next, by error class (the decoder's own classes;
   prefixes cover their variants). The class itself stays on screen as the
   decoder reports it. */
const NEXT_STEPS = [
  [/^(not-catia|not-a-catpart)/, "This does not look like a CATIA V5 file. Check that it is a .CATPart or .CATProduct saved by CATIA V5, not V4 or 3DEXPERIENCE."],
  [/^truncated/, "The file seems to be cut short. Download or copy it again, then drop it here once more."],
  [/^missing-(product-)?file/, "A file the assembly needs is missing. Drop the .CATProduct together with all its .CATPart files, or a .zip of the whole folder."],
  [/^(empty-mesh|empty-geometry-store|missing-geometry-store|no-surface|no-facet-records|no-evaluable-surface|empty-vertex-pool)/, "The file holds no surface this reader can draw yet. Its details in the panels still apply. If you expected a shape, report it with the file's CATIA version."],
  [/^unsupported-surface/, "This kind of surface is not decoded yet. You can report it; the file itself is not needed."],
  [/^(not-manifold|degenerate)/, "The mesh came out broken. You can report it with the error name above."],
  [/^viewer-init/, "Your browser could not start the decoder. Try an up-to-date Chrome, Firefox, Edge or Safari."],
  [/^flat-assembly-error/, "The submarine preview could not load. Reload the page; if it keeps failing, drop a file of your own instead."],
];
function nextStep(cls) {
  const hit = NEXT_STEPS.find(([re]) => re.test(cls || ""));
  return hit ? hit[1] : "You can report it on GitHub with the error name above; the file itself is not needed.";
}

function showError(cls, detail) {
  els.errorPanel.hidden = false;
  els.errorClass.textContent = cls;
  els.errorDetail.textContent = detail;
  const next = document.getElementById("error-next");
  if (next) next.textContent = nextStep(cls);
}

function clearError() {
  els.errorPanel.hidden = true;
  els.errorClass.textContent = "";
  els.errorDetail.textContent = "";
  const next = document.getElementById("error-next");
  if (next) next.textContent = "";
}

function refreshToggles(curveCount) {
  els.curveState.textContent = `${curveCount} loop${curveCount === 1 ? "" : "s"}`;
  els.curvesBtn.disabled = curveCount === 0;
  els.curvesBtn.setAttribute("aria-pressed", showCurves ? "true" : "false");
  els.wireBtn.setAttribute("aria-pressed", showWireframe ? "true" : "false");
  els.edgesBtn.setAttribute("aria-pressed", showEdges ? "true" : "false");
  els.shadingBtn.setAttribute("aria-pressed", showEvenShading ? "true" : "false");
  els.materialBtn.setAttribute("aria-pressed", materialPreset === "native" ? "true" : "false");
}

/* The scripted-check surface (window.viewer): the same state the
   panels render, machine-readable for Playwright acceptance
   (scripts/viewer_acceptance.py and scripts/assembly_viewer_acceptance.py)
   — read-only, never required to use the page. */
const viewerState = {
  status: "idle",
  mode: "part", // "part" | "assembly"
  fileName: null,
  gate: null,
  error: null,
  summary: null,
  inspect: null,
  curveCount: 0,
  curvesVisible: false,
  wireframe: false,
  edgesVisible: true,
  evenShading: false, // flat shading: every fragment shades front-facing
  shading: "smooth", // "smooth" | "flat" (the material state)
  materialPreset: "native", // "native" | "cad-gray"
  creaseAngleDeg: CREASE_ANGLE_DEG,
  view: null, // the CAD-view pose readout (cadviews.js)
  bodies: null, // the visual components (never decoded body boundaries)
  featureSelection: null, // the highlighted feature-census row
  display: null,
  render: null, // the uploaded buffers' readout (publishRenderReadout)
  assembly: null,
};

function publishState() {
  viewerState.curvesVisible = showCurves;
  viewerState.wireframe = showWireframe;
  viewerState.edgesVisible = showEdges;
  viewerState.evenShading = showEvenShading;
  viewerState.shading = showEvenShading ? "flat" : "smooth";
  viewerState.materialPreset = materialPreset;
  viewerState.creaseAngleDeg = CREASE_ANGLE_DEG;
  viewerState.view = orbit.readout();
  window.viewer = viewerState;
}

/* Optional flat-assembly capture input. The ordinary CATProduct path remains
   unchanged; this accepts a generated manifest whose CATPart meshes already
   use assembly-world coordinates (for legacy products with baked placement).
   Keeping this explicit avoids treating undecodable product placements as
   identity during normal uploads. */
async function loadFlatAssemblyFromQuery() {
  const query = new URLSearchParams(window.location.search);
  const manifestPath = query.get("flatAssembly");
  if (!manifestPath) return false;
  const captureMode = query.get("flatCapture") === "1";

  const manifestUrl = new URL(manifestPath, window.location.href);
  if (manifestUrl.origin !== window.location.origin) {
    throw new Error("flat assembly manifest must be served from the viewer's origin");
  }
  const response = await fetch(manifestUrl);
  if (!response.ok) throw new Error(`flat assembly manifest fetch failed: ${response.status}`);
  const manifest = await response.json();
  if (
    manifest.schema !== "catpart-viewer-flat-assembly-v1" ||
    manifest.coordinate_frame !== "mesh-assembly-world" ||
    !Array.isArray(manifest.instances) || manifest.instances.length === 0
  ) {
    throw new Error("invalid flat assembly manifest or coordinate frame");
  }
  if (captureMode) {
    const style = document.createElement("style");
    style.id = "flat-capture-style";
    style.textContent = `
      html, body { margin: 0 !important; width: 100vw !important; height: 100vh !important;
        overflow: hidden !important; background: #080f1d !important; }
      body * { visibility: hidden !important; }
      #scene { visibility: visible !important; position: fixed !important; inset: 0 !important;
        left: 0 !important; top: 0 !important; width: 100vw !important; height: 100vh !important;
        margin: 0 !important; padding: 0 !important; border: 0 !important; border-radius: 0 !important; }
      #capture-title { visibility: visible !important; position: fixed; left: 22px; top: 18px;
        color: #b8d4f1; font: 600 15px system-ui, sans-serif; letter-spacing: .03em;
        text-shadow: 0 1px 4px #000; z-index: 99999; pointer-events: none; }
    `;
    document.head.append(style);
  }

  const meshPackConsumers = new Map();
  const meshPackInfo = new Map();
  for (const pack of Array.isArray(manifest.mesh_packs) ? manifest.mesh_packs : []) {
    if (typeof pack?.url === "string" && typeof pack.sha256 === "string") {
      meshPackInfo.set(new URL(pack.url, manifestUrl).href, {
        sha256: pack.sha256.toLowerCase(),
        compression: pack.compression,
      });
    }
  }
  for (const record of manifest.instances) {
    if (typeof record?.mesh_url === "string" && Number.isSafeInteger(record.mesh_offset)) {
      const packUrl = new URL(record.mesh_url, manifestUrl).href;
      meshPackConsumers.set(packUrl, (meshPackConsumers.get(packUrl) || 0) + 1);
    }
  }
  const meshPackBuffers = new Map();
  async function readMeshPack(meshUrl) {
    let entry = meshPackBuffers.get(meshUrl.href);
    if (!entry) {
      const promise = (async () => {
        const packResponse = await fetch(meshUrl);
        if (!packResponse.ok) throw new Error(`mesh pack fetch failed: ${packResponse.status}`);
        const compressed = await packResponse.arrayBuffer();
        const packInfo = meshPackInfo.get(meshUrl.href);
        if (packInfo?.sha256) {
          const digest = await crypto.subtle.digest("SHA-256", compressed);
          const actualHash = Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
          if (actualHash !== packInfo.sha256) throw new Error("S42 mesh package checksum mismatch");
        }
        if (packInfo?.compression === "gzip") {
          if (typeof DecompressionStream !== "function") {
            throw new Error("this browser cannot decompress the S42 mesh package");
          }
          const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream("gzip"));
          return new Response(stream).arrayBuffer();
        }
        return compressed;
      })();
      entry = { promise, remaining: meshPackConsumers.get(meshUrl.href) || 0 };
      meshPackBuffers.set(meshUrl.href, entry);
    }
    const buffer = await entry.promise;
    entry.remaining -= 1;
    if (entry.remaining <= 0) meshPackBuffers.delete(meshUrl.href);
    return buffer;
  }

  const entries = new Map();
  for (const record of manifest.instances) {
    if (
      !record || typeof record.part_number !== "string" ||
      (typeof record.source_url !== "string" && typeof record.mesh_url !== "string") ||
      entries.has(record.part_number)
    ) {
      throw new Error("flat assembly manifest has an invalid or duplicate part entry");
    }
    entries.set(record.part_number, {
      ...(typeof record.source_url === "string" ? {
        getBytes: async () => {
          const assetUrl = new URL(record.source_url, manifestUrl);
          if (assetUrl.origin !== manifestUrl.origin) {
            throw new Error(`flat assembly part must be same-origin: ${record.part_number}`);
          }
          const partResponse = await fetch(assetUrl);
          if (!partResponse.ok) throw new Error(`part fetch failed: ${partResponse.status}`);
          return new Uint8Array(await partResponse.arrayBuffer());
        },
      } : {}),
      ...(typeof record.mesh_url === "string" ? {
        getGeometry: async () => {
          if (
            !Number.isSafeInteger(record.vertex_count) || record.vertex_count <= 0 ||
            !Number.isSafeInteger(record.triangle_count) || record.triangle_count <= 0
          ) {
            throw new Error(`invalid predecoded mesh counts for ${record.part_number}`);
          }
          const meshUrl = new URL(record.mesh_url, manifestUrl);
          if (meshUrl.origin !== manifestUrl.origin) {
            throw new Error(`flat assembly mesh must be same-origin: ${record.part_number}`);
          }
          const vertexBytes = record.vertex_count * 3 * Float32Array.BYTES_PER_ELEMENT;
          const indexBytes = record.triangle_count * 3 * Uint32Array.BYTES_PER_ELEMENT;
          const meshBytes = vertexBytes + indexBytes;
          if (!Number.isSafeInteger(meshBytes)) {
            throw new Error(`predecoded mesh is too large for ${record.part_number}`);
          }
          const packed = record.mesh_offset !== undefined || record.mesh_length !== undefined;
          let meshBuffer;
          if (packed) {
            if (
              !Number.isSafeInteger(record.mesh_offset) || record.mesh_offset < 0 ||
              !Number.isSafeInteger(record.mesh_length) || record.mesh_length !== meshBytes ||
              !meshPackConsumers.has(meshUrl.href)
            ) {
              throw new Error(`invalid packed mesh range for ${record.part_number}`);
            }
            const packBuffer = await readMeshPack(meshUrl);
            const meshEnd = record.mesh_offset + record.mesh_length;
            if (!Number.isSafeInteger(meshEnd) || meshEnd > packBuffer.byteLength) {
              throw new Error(`packed mesh range exceeds its package for ${record.part_number}`);
            }
            meshBuffer = packBuffer.slice(record.mesh_offset, meshEnd);
          } else {
            const meshResponse = await fetch(meshUrl);
            if (!meshResponse.ok) throw new Error(`mesh fetch failed: ${meshResponse.status}`);
            meshBuffer = await meshResponse.arrayBuffer();
          }
          if (meshBuffer.byteLength !== vertexBytes + indexBytes) {
            throw new Error(`predecoded mesh size mismatch for ${record.part_number}`);
          }
          const vertices = new Float32Array(meshBuffer.slice(0, vertexBytes));
          const triangles = new Uint32Array(meshBuffer.slice(vertexBytes));
          for (const index of triangles) {
            if (index >= record.vertex_count) {
              throw new Error(`predecoded mesh index out of range for ${record.part_number}`);
            }
          }
          return {
            geometry: buildBufferGeometry(vertices, triangles),
            summary: { vertex_count: record.vertex_count, triangle_count: record.triangle_count },
          };
        },
      } : {}),
    });
  }
  const catalog = { resolvePart: (name) => entries.get(name) || null };

  setUIMode("assembly");
  els.drop.classList.add("compact");
  clearGate();
  clearError();
  clearFeatureTree();
  clearScene();
  viewerState.status = "decoding";
  viewerState.fileName = manifest.title || "flat assembly";
  viewerState.error = null;
  viewerState.gate = null;
  viewerState.summary = null;
  viewerState.inspect = null;
  viewerState.assembly = null;
  if (els.assemblyViewNote) els.assemblyViewNote.hidden = true;
  publishState();
  setStatus(`decoding ${manifest.instances.length} assembly parts…`);

  const counts = await assemblyScene.loadAssembly(manifest, catalog, {
    decodeExport: decode_export,
    orbit,
    autoFrame: true,
    onProgress: ({ completed, total }) => {
      const percent = Math.floor((completed / total) * 100);
      setStatus(`Loading S42 mesh preview: ${completed}/${total} parts (${percent}%)…`);
    },
  });
  if (
    counts.totalInstances !== manifest.instances.length ||
    counts.uniqueGeometries !== manifest.instances.length ||
    counts.unresolvedInstances || counts.undecodableInstances
  ) {
    throw new Error(
      `flat assembly is incomplete: ${counts.totalInstances}/${manifest.instances.length} instances, ` +
      `${counts.uniqueGeometries}/${manifest.instances.length} meshes, ` +
      `${counts.unresolvedInstances} unresolved, ${counts.undecodableInstances} undecodable`,
    );
  }
  if (captureMode) {
    assemblyScene.setEdges(false);
    showEdges = false;
  }
  const sphereData = assemblyScene.computeBoundingSphere("world");
  orbit.setPreset(captureMode ? "front" : "iso", {
    center: sphereData.center,
    radius: Math.max(sphereData.radius, 1e-6),
  });
  viewerState.assembly = {
    document: manifest,
    catalog,
    totalInstances: counts.totalInstances,
    placedInstances: counts.placedInstances,
    identityInstances: counts.identityInstances,
    unresolvedInstances: counts.unresolvedInstances,
    undecodableInstances: counts.undecodableInstances,
    uniqueGeometries: counts.uniqueGeometries,
    uniqueMeshAllocations: counts.uniqueGeometries,
    counts: {
      total: counts.totalInstances,
      placed: counts.placedInstances,
      identity: counts.identityInstances,
      unresolved: counts.unresolvedInstances,
      undecodable: counts.undecodableInstances,
    },
    boundingSphere: {
      center: [sphereData.center.x, sphereData.center.y, sphereData.center.z],
      radius: sphereData.radius,
    },
    instances: Array.from(assemblyScene.instances.values()).map((inst) => ({
      instanceName: inst.userData.instanceName,
      partNumber: inst.userData.partNumber,
      status: inst.userData.placementStatus,
      placementStatus: inst.userData.placementStatus,
      transform: inst.userData.transform,
      isPlacedSpatial: inst.userData.isPlacedSpatial,
      visible: inst.visible,
    })),
  };
  els.canvas.hidden = false;
  if (typeof manifest.preview_note === "string" && els.assemblyViewNote) {
    els.assemblyViewNote.textContent = manifest.preview_note;
    els.assemblyViewNote.hidden = false;
  }
  setStatus(`${manifest.title || "flat assembly"} — ${counts.uniqueGeometries} decoded parts`);
  if (captureMode) {
    const label = document.createElement("div");
    label.id = "capture-title";
    label.textContent = `${manifest.title || "flat assembly"} · ${counts.uniqueGeometries}/${manifest.instances.length} meshes`;
    document.body.append(label);
  }
  viewerState.status = "loaded";
  publishState();
  resize();
  return true;
}

/* The current fit bounds for the standard-view buttons: the mesh's
   bounding sphere in part mode (already computed at build time), the
   scene's world bounding sphere in assembly mode. Camera-only work. */
function currentFit() {
  if (viewerState.mode === "assembly") {
    return assemblyScene.computeBoundingSphere("world");
  }
  return sceneBounds || { center: new THREE.Vector3(), radius: 10 };
}

/* The even-shading option (w22): flat shading on the material only —
   three.js derives per-fragment normals from screen-space derivatives
   (always front-facing), so mixed winding in the exported mesh stops
   producing dark faces. The mesh data (vertices, triangles, normals)
   is never touched, and the toggle costs one shader recompile, not a
   geometry pass — safe at Dodge scale. */
function applyMaterialPreset(name) {
  materialPreset = name in MATERIAL_PRESETS ? name : "native";
  const p = MATERIAL_PRESETS[materialPreset];
  const useVertColors = hasNativeTriColors && materialPreset === "native";
  if (solidMaterial) {
    solidMaterial.color.setHex(useVertColors ? 0xffffff : p.color);
    solidMaterial.vertexColors = useVertColors;
    solidMaterial.metalness = p.metalness;
    solidMaterial.roughness = p.roughness;
    solidMaterial.needsUpdate = true;
  }
  for (const inst of assemblyScene.instances.values()) {
    inst.traverse((child) => {
      if (child.isMesh && child.material) {
        const instHasCols = !!(child.geometry && child.geometry.getAttribute("color"));
        const useInstCols = instHasCols && materialPreset === "native";
        child.material.color.setHex(useInstCols ? 0xffffff : p.color);
        child.material.vertexColors = useInstCols;
        child.material.metalness = p.metalness;
        child.material.roughness = p.roughness;
        child.material.needsUpdate = true;
      }
    });
  }
  publishState();
}

function applyEvenShading(on) {
  showEvenShading = !!on;
  if (solidMaterial) {
    solidMaterial.flatShading = showEvenShading;
    solidMaterial.needsUpdate = true;
  }
  for (const inst of assemblyScene.instances.values()) {
    inst.traverse((child) => {
      if (child.isMesh && child.material && child.material.flatShading !== showEvenShading) {
        child.material.flatShading = showEvenShading;
        child.material.needsUpdate = true;
      }
    });
  }
}

/* ---- loading (Part Mode) ---- */

async function loadFile(file) {
  setUIMode("part");
  els.drop.classList.add("compact");
  clearGate();
  clearError();
  clearScene();
  showCurves = false;
  refreshToggles(0);
  viewerState.status = "decoding";
  viewerState.fileName = file.name;
  viewerState.error = null;
  viewerState.gate = null;
  renderQualityBadge(null);
  viewerState.summary = null;
  viewerState.inspect = null;
  viewerState.curveCount = 0;
  viewerState.display = null;
  viewerState.render = null;
  viewerState.assembly = null;
  viewerState.bodies = null;
  viewerState.featureSelection = null;
  publishState();
  setExport(null);
  setStatus(`decoding ${file.name} (${file.size.toLocaleString("en")} B)…`);
  const bytes = new Uint8Array(await file.arrayBuffer());
  let summary = null;
  let decoded = null;
  let doc = null;
  let exportError = null;
  let inspectError = null;
  try {
    decoded = decode_export(bytes);
    summary = decoded.summary;
    viewerState.curveCount = decoded.curves.length;
  } catch (err) {
    exportError = err;
  }
  const displayBlock = summary ? summary.no_surface_display : null;
  const displayPoints = decoded && decoded.points ? decoded.points : null;
  const displaySegments =
    decoded && decoded.curveSegments ? decoded.curveSegments : null;
  // An E5 part has triangles and the block: then the surface is what is drawn.
  const hasDisplay =
    displayBlock !== null &&
    displayBlock !== undefined &&
    displayPoints !== null &&
    decoded.triangles.length === 0 &&
    displayPoints.length > 0; // segments are always indexed into points
  if (decoded) {
    if (decoded.triangles.length > 0) {
      buildMesh(decoded.vertices, decoded.triangles, decoded.triColors || null);
      setExport({
        name: file.name,
        vertices: decoded.vertices,
        triangles: decoded.triangles,
        bbox: summary && summary.bounding_box ? summary.bounding_box : null,
      });
    }
    buildCurves(decoded.curves);
  }
  setDisplayLabel(hasDisplay ? displayBlock.label : null);
  if (hasDisplay) {
    buildDisplayCarriers(displayPoints, displaySegments || new Uint32Array());
  }
  try {
    doc = decode_inspect(bytes);
  } catch (err) {
    inspectError = err;
  }

  if (doc) {
    viewerState.inspect = {
      schema_version: doc.schema_version,
      document_name: doc.document_name,
      detected_version: doc.detected_version,
      kind: doc.kind,
      file_size: doc.file_size,
      container_count: (doc.containers || []).length,
    };
    renderMeta(doc);
  } else if (inspectError && els.meta) {
    els.meta.innerHTML = `<div class="kv"><span>inspect failed</span><code>${esc(
      inspectError.error_class || "unknown",
    )}</code></div><p class="dim">${esc(inspectError.detail || "")}</p>`;
  }

  if (summary) {
    viewerState.summary = {
      vertex_count: summary.vertex_count,
      triangle_count: summary.triangle_count,
      degenerate_triangle_count: summary.degenerate_triangle_count,
      manifold: summary.mesh.manifold,
      mesh: summary.mesh,
      warnings: summary.warnings || [],
      quality: summary.quality || null,
    };
    viewerState.gate = renderGate(summary);
    renderQualityBadge(summary);
    refreshToggles(viewerState.curveCount);
  } else {
    clearGate();
  }
  // The Feature / Spec Tree: the summary's additive block when the
  // export emitted one, the client-side scan over the raw bytes
  // otherwise (the classified-failure parts keep their error panel AND
  // their tree — a name census, never geometry).
  const featureTree =
    summary && summary.feature_tree
      ? summary.feature_tree
      : scanFeatureTree(bytes);
  const hasGeometry =
    (summary && summary.triangle_count > 0) ||
    hasDisplay ||
    (decoded && decoded.triangles.length > 0);
  renderFeatureTree(featureTree, hasGeometry);

  // A decode can succeed and still export no surface. Two outcomes are
  // distinct and never conflated:
  //  - the part carries decoded carriers (points / law-pinned curve
  //    segments): it renders as exactly that, labelled "no surface —
  //    showing N points, M curve segments", and is never described as a
  //    surface render;
  //  - it carries nothing (0 points / 0 curve segments / 0 triangles):
  //    the named §3.4 empty-mesh failure, with the counts still on screen.
  const emptyMesh = summary !== null && summary.triangle_count === 0;
  viewerState.display = hasDisplay
    ? {
        mode: "no-surface",
        label: displayBlock.label,
        pointCount: displayPoints.length / 3,
        curveSegmentCount: displaySegments ? displaySegments.length / 2 : 0,
        drawn: displayGroup
          ? {
              points: displayGroup.children.some((child) => child.isPoints),
              segments: displayGroup.children.some(
                (child) => child.isLineSegments,
              ),
            }
          : { points: false, segments: false },
      }
    : null;
  els.canvas.hidden = !summary || (emptyMesh && !hasDisplay);
  if (exportError) {
    viewerState.error = {
      error_class: exportError.error_class || null,
      detail: exportError.detail || String(exportError),
    };
    showError(
      viewerState.error.error_class || "unknown",
      viewerState.error.detail,
    );
    setStatus(`${file.name}: decode failed`);
    viewerState.status = "failed";
  } else if (emptyMesh && !hasDisplay) {
    const reason =
      `${CHECK_EMPTY_MESH}: ${summary.vertex_count} vertices decoded, ` +
      `${summary.triangle_count} triangles`;
    viewerState.error = {
      error_class: CHECK_EMPTY_MESH,
      detail: `${reason} — the export carries no drawable surface`,
    };
    showError(viewerState.error.error_class, viewerState.error.detail);
    setStatus(`${file.name} — ${reason}`);
    viewerState.status = "failed";
  } else if (hasDisplay) {
    setStatus(
      `${file.name} — ${displayBlock.label} ` +
        "(decoded carriers, not a surface render)",
    );
    viewerState.status = "loaded";
  } else {
    setStatus(
      `${file.name} — ${summary.vertex_count} vertices, ` +
        `${summary.triangle_count} triangles`,
    );
    viewerState.status = "loaded";
  }
  publishState();
  resize();
}

/* ---- loading (Assembly Mode) ---- */

async function loadAssemblyFromCatalog(catalog, preferredRoot = null) {
  activeCatalog = catalog;
  setUIMode("assembly");
  els.drop.classList.add("compact");
  clearGate();
  clearError();
  clearFeatureTree();
  clearScene();
  viewerState.status = "decoding";
  viewerState.error = null;
  viewerState.gate = null;
  renderQualityBadge(null);
  viewerState.summary = null;
  viewerState.inspect = null;
  viewerState.assembly = null;
  viewerState.bodies = null;
  viewerState.featureSelection = null;
  publishState();

  const candidates = catalog.getProducts();
  if (candidates.length === 0) {
    throw {
      error_class: "missing-product-file",
      detail: "No .CATProduct file found in uploaded archive or folder",
    };
  }

  let rootProduct = null;
  if (preferredRoot) {
    rootProduct = catalog.resolveProduct(preferredRoot) || catalog.byPath.get(preferredRoot);
  }
  if (!rootProduct) {
    rootProduct = candidates[0];
  }

  viewerState.fileName = rootProduct.name;
  setStatus(`decoding product ${rootProduct.name}…`);

  const bytes = await rootProduct.getBytes();
  const doc = decode_product_structure(bytes);

  // Load into AssemblyScene (instancing, GPU buffer pool, bounds)
  const counts = await assemblyScene.loadAssembly(doc, catalog, {
    decodeExport: decode_export,
    orbit,
    autoFrame: true,
  });

  // Load into AssemblyUI (instance tree, badges, inspector, summary bar)
  assemblyUI.setAssembly(doc, catalog);
  if (candidates.length > 1) {
    assemblyUI.setProductList(candidates, rootProduct.name);
  } else {
    assemblyUI.setProductList([]);
  }

  const sphereData = assemblyScene.computeBoundingSphere("world");
  // Settle into the CATIA isometric view for the loaded product (the
  // autoFrame's plain fit already ran inside loadAssembly).
  orbit.setPreset("iso", {
    center: sphereData.center,
    radius: Math.max(sphereData.radius, 1e-6),
  });

  viewerState.assembly = {
    document: doc,
    catalog: catalog,
    totalInstances: counts.totalInstances,
    placedInstances: counts.placedInstances,
    identityInstances: counts.identityInstances,
    unresolvedInstances: counts.unresolvedInstances,
    undecodableInstances: counts.undecodableInstances,
    uniqueGeometries: counts.uniqueGeometries,
    uniqueMeshAllocations: counts.uniqueGeometries,
    counts: {
      total: counts.totalInstances,
      placed: counts.placedInstances,
      identity: counts.identityInstances,
      unresolved: counts.unresolvedInstances,
      undecodable: counts.undecodableInstances,
    },
    tallies: {
      total: counts.totalInstances,
      placed: counts.placedInstances,
      identity: counts.identityInstances,
      unresolved: counts.unresolvedInstances,
      undecodable: counts.undecodableInstances,
    },
    boundingSphere: {
      center: [sphereData.center.x, sphereData.center.y, sphereData.center.z],
      radius: sphereData.radius,
    },
    instances: Array.from(assemblyScene.instances.values()).map((inst) => ({
      instanceName: inst.userData.instanceName,
      partNumber: inst.userData.partNumber,
      status: inst.userData.placementStatus,
      placementStatus: inst.userData.placementStatus,
      transform: inst.userData.transform,
      isPlacedSpatial: inst.userData.isPlacedSpatial,
      visible: inst.visible,
    })),
  };

  els.canvas.hidden = false;
  const allUnresolved =
    counts.totalInstances > 0 &&
    counts.unresolvedInstances === counts.totalInstances &&
    counts.placedInstances === 0 &&
    counts.identityInstances === 0;
  setStatus(
    allUnresolved
      ? `${rootProduct.name} — ${counts.totalInstances} unresolved instance${counts.totalInstances === 1 ? "" : "s"}: ` +
          `a .CATProduct contains no 3D mesh; drop the folder, a .zip, or select the .CATProduct together with its .CATPart files.`
      : `${rootProduct.name} — ${counts.totalInstances} instance${counts.totalInstances === 1 ? "" : "s"} ` +
          `(${counts.placedInstances} placed, ${counts.identityInstances} identity, ` +
          `${counts.unresolvedInstances} unresolved, ${counts.undecodableInstances} undecodable)`,
  );
  viewerState.status = "loaded";
  publishState();
  resize();
}

/* ---- Input Handling (Single Part vs Multi-File / Assembly) ---- */

async function loadS42MeshCollection(catalog) {
  const manifest = buildS42FlatManifest(catalog);
  activeCatalog = catalog;
  setUIMode("assembly");
  els.assemblyPanel.hidden = true;
  els.inspectorPanel.hidden = true;
  els.explodedToolbar.hidden = true;
  els.drop.classList.add("compact");
  clearGate();
  clearError();
  clearFeatureTree();
  clearScene();
  els.canvas.hidden = false;

  viewerState.status = "decoding";
  viewerState.fileName = manifest.title;
  viewerState.error = null;
  viewerState.gate = null;
  viewerState.summary = null;
  viewerState.inspect = null;
  viewerState.assembly = null;
  publishState();
  setStatus(`Preparing the S42 mesh view: 0/${manifest.instances.length} parts…`);

  // Avoid retaining the 785 MiB source folder in JS memory. File.arrayBuffer()
  // is read once per part; only decoded mesh geometry remains in the scene.
  const meshCatalog = {
    resolvePart(partNumber) {
      const entry = catalog.resolvePart(partNumber);
      if (!entry) return null;
      return {
        getBytes: async () => {
          if (entry.file && typeof entry.file.arrayBuffer === "function") {
            return new Uint8Array(await entry.file.arrayBuffer());
          }
          return entry.getBytes();
        },
      };
    },
  };

  const counts = await assemblyScene.loadAssembly(manifest, meshCatalog, {
    decodeExport: decode_export,
    orbit,
    autoFrame: false,
    onProgress: ({ completed, total }) => {
      const percent = Math.floor((completed / total) * 100);
      setStatus(`Decoding S42 mesh view: ${completed}/${total} parts (${percent}%)…`);
    },
  });

  if (
    counts.totalInstances !== S42_RENDERED_PART_COUNT ||
    counts.uniqueGeometries !== S42_RENDERED_PART_COUNT ||
    counts.unresolvedInstances || counts.undecodableInstances
  ) {
    throw new Error(
      `S42 mesh view is incomplete: ${counts.uniqueGeometries}/${S42_RENDERED_PART_COUNT} meshes decoded; ` +
      `${counts.unresolvedInstances} unresolved and ${counts.undecodableInstances} undecodable.`,
    );
  }

  const sphereData = assemblyScene.computeBoundingSphere("world");
  orbit.setPreset("iso", {
    center: sphereData.center,
    radius: Math.max(sphereData.radius, 1e-6),
  });
  viewerState.assembly = {
    document: manifest,
    catalog,
    kind: "s42-unique-mesh-view",
    totalInstances: counts.totalInstances,
    placedInstances: counts.placedInstances,
    identityInstances: counts.identityInstances,
    unresolvedInstances: counts.unresolvedInstances,
    undecodableInstances: counts.undecodableInstances,
    uniqueGeometries: counts.uniqueGeometries,
    uniqueMeshAllocations: counts.uniqueGeometries,
    counts: {
      total: counts.totalInstances,
      placed: counts.placedInstances,
      identity: counts.identityInstances,
      unresolved: counts.unresolvedInstances,
      undecodable: counts.undecodableInstances,
    },
    boundingSphere: {
      center: [sphereData.center.x, sphereData.center.y, sphereData.center.z],
      radius: sphereData.radius,
    },
  };
  els.assemblyViewNote.hidden = false;
  setStatus(`TR-1700 S42 — ${counts.uniqueGeometries}/${S42_RENDERED_PART_COUNT} unique part meshes decoded`);
  viewerState.status = "loaded";
  publishState();
  resize();
}

async function handleUploadedInputs(inputs) {
  let isSinglePart = false;
  if (inputs instanceof FileList || Array.isArray(inputs)) {
    if (inputs.length === 1) {
      const name = inputs[0].name.toLowerCase();
      if (name.endsWith(".catpart") && !name.endsWith(".zip")) {
        isSinglePart = true;
      }
    }
  } else if (inputs && inputs.name) {
    const name = inputs.name.toLowerCase();
    if (name.endsWith(".catpart") && !name.endsWith(".zip")) {
      isSinglePart = true;
    }
  }

  if (isSinglePart) {
    const file = inputs[0] || inputs;
    await loadFile(file);
    return;
  }

  try {
    const result = await ingestFiles(inputs);
    if (isS42Catalog(result.catalog)) {
      await loadS42MeshCollection(result.catalog);
    } else if (result.hasRootProduct && result.rootProduct) {
      await loadAssemblyFromCatalog(result.catalog, result.rootProduct.name);
    } else if (result.partsCount > 0 && result.productsCount === 0) {
      const firstPart = result.catalog.getParts()[0];
      const bytes = await firstPart.getBytes();
      const fakeFile = new File([bytes], firstPart.name);
      await loadFile(fakeFile);
    } else {
      throw {
        error_class: "missing-product-file",
        detail: "No .CATProduct file found in uploaded files or archive",
      };
    }
  } catch (err) {
    clearScene();
    els.canvas.hidden = true;
    setUIMode("part");
    els.drop.classList.remove("compact");
    viewerState.status = "failed";
    viewerState.fileName = null;
    viewerState.error = {
      error_class: err.error_class || "ingest-error",
      detail: err.detail || String(err),
    };
    showError(viewerState.error.error_class, viewerState.error.detail);
    setStatus("Failed to load assembly");
    publishState();
  }
}

/* ---- inputs listeners ---- */

els.input.addEventListener("change", () => {
  if (els.input.files && els.input.files.length > 0) {
    handleUploadedInputs(els.input.files);
  }
  els.input.value = "";
});

els.s42FolderButton.addEventListener("click", () => els.s42FolderInput.click());
els.s42FolderInput.addEventListener("change", () => {
  if (els.s42FolderInput.files && els.s42FolderInput.files.length > 0) {
    handleUploadedInputs(els.s42FolderInput.files);
  }
  els.s42FolderInput.value = "";
});

els.drop.addEventListener("click", () => els.input.click());
els.drop.addEventListener("dragover", (ev) => {
  ev.preventDefault();
  els.drop.classList.add("over");
});
els.drop.addEventListener("dragleave", () => els.drop.classList.remove("over"));
els.drop.addEventListener("drop", (ev) => {
  ev.preventDefault();
  els.drop.classList.remove("over");
  if (ev.dataTransfer) {
    handleUploadedInputs(ev.dataTransfer);
  }
});

els.curvesBtn.addEventListener("click", () => {
  showCurves = !showCurves;
  if (curveGroup) curveGroup.visible = showCurves;
  assemblyScene.setCurvesVisible(showCurves);
  refreshToggles(viewerState.curveCount);
  publishState();
});

els.wireBtn.addEventListener("click", () => {
  showWireframe = !showWireframe;
  if (solidMaterial) solidMaterial.wireframe = showWireframe;
  assemblyScene.setWireframe(showWireframe);
  refreshToggles(viewerState.curveCount);
  publishState();
});

els.edgesBtn.addEventListener("click", () => {
  showEdges = !showEdges;
  refreshEdgesVisibility();
  assemblyScene.setEdges(showEdges);
  refreshToggles(viewerState.curveCount);
  publishState();
});

els.shadingBtn.addEventListener("click", () => {
  applyEvenShading(!showEvenShading);
  els.shadingBtn.setAttribute("aria-pressed", showEvenShading ? "true" : "false");
  refreshToggles(viewerState.curveCount);
  publishState();
});

els.materialBtn.addEventListener("click", () => {
  applyMaterialPreset(materialPreset === "native" ? "cad-gray" : "native");
  els.materialBtn.setAttribute("aria-pressed", materialPreset === "native" ? "true" : "false");
});

for (const name of VIEW_NAMES) {
  els.viewButtons[name].addEventListener("click", () => {
    orbit.setPreset(name, currentFit(), () => publishState());
    publishState();
  });
}

els.featureTree.addEventListener("click", (ev) => {
  const button = ev.target.closest("button.feature-row");
  if (!button) return;
  onFeatureRowClick(button);
  publishState();
});

els.bodiesList.addEventListener("click", (ev) => {
  const toggle = ev.target.closest("button.body-toggle");
  if (toggle) {
    const k = Number(toggle.dataset.body);
    const comp = bodiesComponents && bodiesComponents[k];
    if (!comp) return;
    comp.visible = !comp.visible;
    comp.mesh.visible = comp.visible;
    refreshEdgesVisibility();
    const allVisible = bodiesComponents.every((c) => c.visible);
    viewerState.bodies = {
      count: bodiesComponents.length,
      components: bodiesComponents.map((c) => ({ triangles: c.triangles, visible: c.visible })),
      allVisible,
      measuring: false,
    };
    renderBodiesPanel();
    publishState();
    return;
  }
  const showAll = ev.target.closest("button.bodies-show-all");
  if (showAll) {
    for (const comp of bodiesComponents) {
      comp.visible = true;
      comp.mesh.visible = true;
    }
    refreshEdgesVisibility();
    viewerState.bodies = {
      count: bodiesComponents.length,
      components: bodiesComponents.map((c) => ({ triangles: c.triangles, visible: c.visible })),
      allVisible: true,
      measuring: false,
    };
    renderBodiesPanel();
    publishState();
  }
});

/* ---- boot: the wasm module initialises before the first decode ---- */

init()
  .then(async () => {
    els.s42FolderButton.disabled = false;
    setStatus("Drop a .CATPart, .CATProduct, or .zip — runs fully in your browser.");
    resize();
    try {
      if (await loadFlatAssemblyFromQuery()) {
        shareSource = { flatAssembly: new URLSearchParams(location.search).get("flatAssembly") };
      }
    } catch (err) {
      clearScene();
      els.canvas.hidden = true;
      document.getElementById("flat-capture-style")?.remove();
      document.getElementById("capture-title")?.remove();
      setUIMode("part");
      els.drop.classList.remove("compact");
      viewerState.status = "failed";
      viewerState.fileName = null;
      viewerState.error = { error_class: "flat-assembly-error", detail: String(err) };
      showError(viewerState.error.error_class, viewerState.error.detail);
      setStatus("Failed to load flat assembly");
      publishState();
    }
    // Sample parts: small synthetic files from tests/fixtures_gen.py, for a
    // visitor with no CATIA file at hand. Same path as a dropped file.
    // Stored as .sample so no .CATPart file sits in the repository (the
    // corpus rule); the viewer gets it under its CATIA name.
    const loadSample = async (file) => {
      const url = new URL(`samples/${file}`, import.meta.url);
      const response = await fetch(url);
      if (!response.ok) {
        setStatus(`sample fetch failed: ${response.status}`);
        return;
      }
      const name = file.replace(/\.sample$/, ".CATPart");
      await handleUploadedInputs([new File([await response.arrayBuffer()], name)]);
      if (viewerState.status === "loaded") shareSource = { sample: file };
    };
    document.querySelectorAll("button[data-sample]").forEach((btn) => {
      btn.disabled = false;
      btn.addEventListener("click", () => loadSample(btn.dataset.sample.replace(/^samples\//, "")));
    });
    // ?sample=box.sample (the gallery's "Open this file in the viewer").
    const askedSample = new URLSearchParams(location.search).get("sample");
    if (askedSample && /^[a-z0-9-]+\.sample$/.test(askedSample)) await loadSample(askedSample);
    // Files dropped on the home page arrive through this browser's own storage
    // (../handoff.js): nothing is uploaded, and they are deleted as they are read.
    if (new URLSearchParams(location.search).has("from-home") && window.CardisHandoff) {
      const handed = await window.CardisHandoff.take();
      if (handed.length > 0) await handleUploadedInputs(handed);
    }
    applySharedView();
  })
  .catch((err) => {
    setStatus("the viewer failed to initialise");
    showError("viewer-init", String(err));
    viewerState.status = "failed";
    publishState();
  });
resize();
publishState();

// On small screens the technical side panels start folded, so the canvas
// and its controls come first; each opens with a tap.
if (window.matchMedia && window.matchMedia("(max-width: 900px)").matches) {
  document.querySelectorAll("details.fold").forEach((d) => d.removeAttribute("open"));
}

/* ---- Viewer tools (2026-12-21): find a part, tap to pick, section cut,
   save image, full screen, keyboard. Each is camera, clipping or DOM work
   only: none changes what was decoded. ---- */

// Find a part by name in the assembly tree (the submarine has 756).
const searchInput = document.getElementById("assembly-search");
const searchCount = document.getElementById("assembly-search-count");
function filterTree() {
  const q = (searchInput.value || "").trim().toLowerCase();
  const items = document.querySelectorAll("#assembly-tree-container .assembly-tree > li");
  let shown = 0;
  items.forEach((li) => {
    const hit = !q || li.textContent.toLowerCase().includes(q);
    li.hidden = !hit;
    if (hit) shown += 1;
  });
  searchCount.textContent = q ? `${shown} of ${items.length}` : "";
}
if (searchInput) {
  searchInput.addEventListener("input", filterTree);
  // A new tree (another product or file) re-applies the current filter.
  new MutationObserver(() => { if (searchInput.value) filterTree(); })
    .observe(els.assemblyTreeContainer, { childList: true });
}

// Tap or click a part of an assembly in 3D to select it in the tree.
{
  const raycaster = new THREE.Raycaster();
  let down = null;
  els.canvas.addEventListener("pointerdown", (ev) => {
    down = { x: ev.clientX, y: ev.clientY, t: performance.now(), id: ev.pointerId };
  });
  els.canvas.addEventListener("pointerup", (ev) => {
    const d = down;
    down = null;
    if (measuring) return;
    if (!d || d.id !== ev.pointerId || viewerState.mode !== "assembly" || !assemblyScene.root) return;
    if (Math.hypot(ev.clientX - d.x, ev.clientY - d.y) > 6 || performance.now() - d.t > 500) return;
    const rect = els.canvas.getBoundingClientRect();
    const ndc = new THREE.Vector2(
      ((ev.clientX - rect.left) / rect.width) * 2 - 1,
      -((ev.clientY - rect.top) / rect.height) * 2 + 1,
    );
    raycaster.setFromCamera(ndc, camera);
    const cut = renderer.clippingPlanes.length ? renderer.clippingPlanes[0] : null;
    const hit = firstVisibleHit(
      raycaster
        .intersectObject(assemblyScene.root, true)
        .filter((h) => /__mesh$/.test(h.object.name || "")),
      cut,
    );
    if (!hit) return;
    const name = hit.object.name.replace(/__mesh$/, "");
    assemblyUI.selectInstance(name);
    const row = assemblyUI.getSelectedNodeElement && assemblyUI.getSelectedNodeElement();
    if (row && row.scrollIntoView) row.scrollIntoView({ block: "nearest" });
  });
}

// Section cut: one clipping plane across the model, along X, Y or Z.
const sectionBtn = document.getElementById("section-toggle");
const sectionTools = document.getElementById("section-tools");
const sectionAxis = document.getElementById("section-axis");
const sectionSlider = document.getElementById("section-slider");
const sectionPlane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
function applySection() {
  const on = sectionBtn.getAttribute("aria-pressed") === "true";
  sectionTools.hidden = !on;
  if (!on) {
    renderer.clippingPlanes = [];
    return;
  }
  const fit = currentFit();
  const axis = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] }[sectionAxis.value];
  const normal = new THREE.Vector3(...axis);
  const c = normal.dot(fit.center);
  const at = c - fit.radius + (2 * fit.radius * Number(sectionSlider.value)) / 1000;
  // Keep what lies below the cut: the plane faces back along the axis.
  sectionPlane.normal.copy(normal).negate();
  sectionPlane.constant = at;
  renderer.clippingPlanes = [sectionPlane];
}
if (sectionBtn) {
  sectionBtn.addEventListener("click", () => {
    sectionBtn.setAttribute("aria-pressed", String(sectionBtn.getAttribute("aria-pressed") !== "true"));
    applySection();
  });
  sectionAxis.addEventListener("change", applySection);
  sectionSlider.addEventListener("input", applySection);
}

// Save what the canvas shows as a PNG (rendered again first, so the
// picture is the current frame).
const savePng = document.getElementById("save-png");
if (savePng) {
  savePng.addEventListener("click", () => {
    renderer.render(scene, camera);
    els.canvas.toBlob((blob) => {
      if (!blob) return;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      const base = (viewerState.fileName || "cardis-view").replace(/\.[^.]+$/, "");
      a.download = `${base}.png`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    }, "image/png");
  });
}

// Full screen for the canvas and its controls, where the browser allows it.
const fullBtn = document.getElementById("fullscreen-toggle");
const stage = els.canvas.closest(".stage") || els.canvas.parentElement;
if (fullBtn && stage && stage.requestFullscreen) {
  fullBtn.hidden = false;
  fullBtn.addEventListener("click", () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else stage.requestFullscreen().catch(() => {});
  });
  document.addEventListener("fullscreenchange", () => {
    fullBtn.textContent = document.fullscreenElement ? "Exit full screen" : "Full screen";
    resize();
  });
}

// Measure: inline metrology bar with distance, face-angle, and
// parallel-face clearance modes, unit conversion from assumed mm file
// units, live hover reticle, and persistent measurement list
// (payload-blocks §5.3).
var measuring = false;
var measureMode = "distance";
var measureEntries = [];
var measureNextId = 1;
var activeMeasureId = null;
var pendingPick = null;
var pendingGroup = null;
var hoverReticle = null;

const MEASURE_COLOR = 0xff5a36;
const MEASURE_ACTIVE_COLOR = 0xffc857;
const RETICLE_Z = new THREE.Vector3(0, 0, 1);
const RETICLE_X = new THREE.Vector3(1, 0, 0);
const measureRaycaster = new THREE.Raycaster();
const measureNdc = new THREE.Vector2();

const measureBtn = document.getElementById("measure-toggle");
const measureTools = document.getElementById("measure-tools");
const measureModeSelect = document.getElementById("measure-mode");
const measureUnitsGroup = document.getElementById("measure-units");
const measureClearBtn = document.getElementById("measure-clear");
const measureReadout = document.getElementById("measure-readout");
const measureListBox = document.getElementById("measure-list-box");
const measureList = document.getElementById("measure-list");
const measureUnitNote = document.getElementById("measure-unit-note");

function disposeObject3D(obj) {
  if (!obj) return;
  obj.traverse((c) => {
    if (c.geometry) c.geometry.dispose();
    if (Array.isArray(c.material)) {
      c.material.forEach((m) => m && m.dispose());
    } else if (c.material) {
      c.material.dispose();
    }
  });
}

function setMeasureStatus(text, isWarn = false) {
  if (!measureReadout) return;
  measureReadout.textContent = text;
  measureReadout.classList.toggle("warn", Boolean(isWarn));
  measureReadout.hidden = !text;
}

function clearPendingPick() {
  pendingPick = null;
  if (pendingGroup) {
    scene.remove(pendingGroup);
    disposeObject3D(pendingGroup);
    pendingGroup = null;
  }
}

function ensureHoverReticle() {
  if (hoverReticle) return hoverReticle;
  const g = new THREE.Group();
  const mat = new THREE.LineBasicMaterial({ color: MEASURE_COLOR, depthTest: false });
  const ringPts = [];
  const segs = 32;
  for (let i = 0; i < segs; i++) {
    const a = (i / segs) * Math.PI * 2;
    ringPts.push(new THREE.Vector3(Math.cos(a), Math.sin(a), 0));
  }
  const ring = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(ringPts), mat);
  ring.renderOrder = 12;
  g.add(ring);

  const ticks = new THREE.LineSegments(
    new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(-1.45, 0, 0), new THREE.Vector3(-0.7, 0, 0),
      new THREE.Vector3(0.7, 0, 0), new THREE.Vector3(1.45, 0, 0),
      new THREE.Vector3(0, -1.45, 0), new THREE.Vector3(0, -0.7, 0),
      new THREE.Vector3(0, 0.7, 0), new THREE.Vector3(0, 1.45, 0),
    ]),
    mat.clone(),
  );
  ticks.renderOrder = 12;
  g.add(ticks);

  const dot = new THREE.Mesh(
    new THREE.SphereGeometry(0.18, 12, 10),
    new THREE.MeshBasicMaterial({ color: MEASURE_COLOR, depthTest: false }),
  );
  dot.renderOrder = 12;
  g.add(dot);

  g.visible = false;
  scene.add(g);
  hoverReticle = g;
  return g;
}

function hideHoverReticle() {
  if (hoverReticle) hoverReticle.visible = false;
}

function raycastMeasureTarget(ev) {
  const target = viewerState.mode === "assembly" ? assemblyScene.root : meshObject;
  if (!target) return null;
  const rect = els.canvas.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return null;
  measureNdc.set(
    ((ev.clientX - rect.left) / rect.width) * 2 - 1,
    -((ev.clientY - rect.top) / rect.height) * 2 + 1,
  );
  measureRaycaster.setFromCamera(measureNdc, camera);
  const cut = renderer.clippingPlanes.length ? renderer.clippingPlanes[0] : null;
  return firstVisibleHit(measureRaycaster.intersectObject(target, true), cut) || null;
}

function updateHoverReticle(ev) {
  const hit = raycastMeasureTarget(ev);
  if (!hit) {
    hideHoverReticle();
    return;
  }
  const reticle = ensureHoverReticle();
  const normal = worldFaceNormal(hit);
  reticle.position.copy(hit.point);
  if (normal) {
    if (normal.dot(RETICLE_Z) < -0.9999) {
      reticle.quaternion.setFromAxisAngle(RETICLE_X, Math.PI);
    } else {
      reticle.quaternion.setFromUnitVectors(RETICLE_Z, normal);
    }
  } else {
    reticle.quaternion.identity();
  }
  const distToCam = camera.position.distanceTo(hit.point);
  const scale = Math.max(distToCam * 0.015, Math.max(currentFit().radius, 1e-6) * 0.01);
  reticle.scale.setScalar(scale);
  reticle.visible = true;
}

function addMarkerDot(group, point, radius, color) {
  const dot = new THREE.Mesh(
    new THREE.SphereGeometry(radius, 16, 12),
    new THREE.MeshBasicMaterial({ color, depthTest: false }),
  );
  dot.position.copy(point);
  dot.renderOrder = 11;
  group.add(dot);
}

function addOverlayLine(group, points, color, opacity = 1) {
  const mat = new THREE.LineBasicMaterial({
    color,
    depthTest: false,
    transparent: opacity < 1,
    opacity,
  });
  const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), mat);
  line.renderOrder = 10;
  group.add(line);
}

function drawPendingPick() {
  if (pendingGroup) {
    scene.remove(pendingGroup);
    disposeObject3D(pendingGroup);
    pendingGroup = null;
  }
  if (!pendingPick) return;
  const g = new THREE.Group();
  const fitR = Math.max(currentFit().radius, 1e-6);
  const dotR = fitR * 0.012;
  addMarkerDot(g, pendingPick.point, dotR, MEASURE_COLOR);
  if ((measureMode === "angle" || measureMode === "parallel") && pendingPick.normal) {
    const tip = pendingPick.point.clone().addScaledVector(pendingPick.normal, fitR * 0.08);
    addOverlayLine(g, [pendingPick.point, tip], MEASURE_COLOR);
  }
  scene.add(g);
  pendingGroup = g;
}

function buildEntryOverlay(entry, isActive) {
  const g = new THREE.Group();
  const fitR = Math.max(currentFit().radius, 1e-6);
  const color = isActive ? MEASURE_ACTIVE_COLOR : MEASURE_COLOR;
  const dotR = fitR * (isActive ? 0.016 : 0.012);

  if (entry.type === "distance") {
    addMarkerDot(g, entry.p1, dotR, color);
    addMarkerDot(g, entry.p2, dotR, color);
    addOverlayLine(g, [entry.p1, entry.p2], color);
  } else if (entry.type === "angle") {
    const tickLen = fitR * (isActive ? 0.11 : 0.085);
    addMarkerDot(g, entry.p1, dotR, color);
    addMarkerDot(g, entry.p2, dotR, color);
    addOverlayLine(g, [entry.p1, entry.p1.clone().addScaledVector(entry.n1, tickLen)], color);
    addOverlayLine(g, [entry.p2, entry.p2.clone().addScaledVector(entry.n2, tickLen)], color);
    addOverlayLine(g, [entry.p1, entry.p2], color, 0.7);
  } else if (entry.type === "parallel") {
    addMarkerDot(g, entry.p1, dotR, color);
    addMarkerDot(g, entry.p2, dotR, color);
    addOverlayLine(g, [entry.p1, entry.projectedPoint], color);
    if (entry.projectedPoint.distanceTo(entry.p2) > fitR * 1e-4) {
      addMarkerDot(g, entry.projectedPoint, dotR * 0.65, color);
      addOverlayLine(g, [entry.projectedPoint, entry.p2], color, 0.45);
    }
  }
  return g;
}

function rebuildEntryOverlay(entry) {
  if (entry.group) {
    scene.remove(entry.group);
    disposeObject3D(entry.group);
  }
  entry.group = buildEntryOverlay(entry, entry.id === activeMeasureId);
  scene.add(entry.group);
}

function setActiveMeasurement(id) {
  if (activeMeasureId === id) return;
  const prevId = activeMeasureId;
  activeMeasureId = id;
  for (const entry of measureEntries) {
    if (entry.id === prevId || entry.id === activeMeasureId) {
      rebuildEntryOverlay(entry);
    }
  }
  renderMeasureList();
}

function removeMeasurement(id) {
  const idx = measureEntries.findIndex((e) => e.id === id);
  if (idx === -1) return;
  const [removed] = measureEntries.splice(idx, 1);
  if (removed.group) {
    scene.remove(removed.group);
    disposeObject3D(removed.group);
    removed.group = null;
  }
  if (activeMeasureId === id) {
    activeMeasureId = measureEntries.length ? measureEntries[measureEntries.length - 1].id : null;
    const nextActive = measureEntries.find((e) => e.id === activeMeasureId);
    if (nextActive) rebuildEntryOverlay(nextActive);
  }
  renderMeasureList();
}

function renderMeasureList() {
  if (measureUnitNote) {
    measureUnitNote.textContent = unitAssumptionNote(measureUnit);
  }
  if (!measureList || !measureListBox) return;
  measureList.innerHTML = "";
  measureListBox.hidden = measureEntries.length === 0;
  for (const entry of measureEntries) {
    const li = document.createElement("li");
    li.className = "measure-row" + (entry.id === activeMeasureId ? " active" : "");
    li.dataset.measureId = String(entry.id);
    li.tabIndex = 0;

    const text = document.createElement("span");
    text.className = "measure-row-text";
    text.textContent = formatMeasurementRow(entry, measureUnit);

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "measure-remove";
    removeBtn.setAttribute("aria-label", "Remove measurement");
    removeBtn.textContent = "×";
    removeBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      removeMeasurement(entry.id);
    });

    li.addEventListener("click", () => setActiveMeasurement(entry.id));
    li.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        setActiveMeasurement(entry.id);
      }
    });

    li.appendChild(text);
    li.appendChild(removeBtn);
    measureList.appendChild(li);
  }
}

function clearMeasure() {
  clearPendingPick();
  hideHoverReticle();
  for (const entry of measureEntries) {
    if (entry.group) {
      scene.remove(entry.group);
      disposeObject3D(entry.group);
      entry.group = null;
    }
  }
  measureEntries = [];
  activeMeasureId = null;
  renderMeasureList();
  setMeasureStatus(measuring ? measurePrompt(measureMode, 0) : "", false);
}

function setMeasureUnit(nextUnit) {
  measureUnit = normalizeUnit(nextUnit);
  if (measureUnitsGroup) {
    measureUnitsGroup.querySelectorAll("button[data-unit]").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.unit === measureUnit));
    });
  }
  updateSizeReadout();
  renderMeasureList();
  if (measuring && activeMeasureId !== null && !pendingPick) {
    const active = measureEntries.find((e) => e.id === activeMeasureId);
    if (active) setMeasureStatus(formatMeasurementRow(active, measureUnit), false);
  }
}

function appendMeasurement(entry) {
  entry.id = measureNextId++;
  const prevActiveId = activeMeasureId;
  activeMeasureId = entry.id;
  const prevActive = measureEntries.find((e) => e.id === prevActiveId);
  if (prevActive) rebuildEntryOverlay(prevActive);
  entry.group = buildEntryOverlay(entry, true);
  scene.add(entry.group);
  measureEntries.push(entry);
  renderMeasureList();
  setMeasureStatus(formatMeasurementRow(entry, measureUnit), false);
}

function measureAt(ev) {
  const hit = raycastMeasureTarget(ev);
  if (!hit) {
    setMeasureStatus("Measure: that tap missed the model, try again", true);
    return;
  }
  const point = hit.point.clone();
  const normal = worldFaceNormal(hit);
  if ((measureMode === "angle" || measureMode === "parallel") && !normal) {
    setMeasureStatus("Measure: could not read a face normal on that triangle, try another face", true);
    return;
  }

  if (!pendingPick) {
    pendingPick = { point, normal };
    drawPendingPick();
    setMeasureStatus(measurePrompt(measureMode, 1), false);
    return;
  }

  const first = pendingPick;
  clearPendingPick();
  const isExploded = viewerState.mode === "assembly" && assemblyScene.explodedScale > 0;

  if (measureMode === "distance") {
    const { distance, dx, dy, dz } = computeDistance(first.point, point);
    appendMeasurement({
      type: "distance",
      p1: first.point,
      p2: point,
      distanceMm: distance,
      dxMm: dx,
      dyMm: dy,
      dzMm: dz,
      exploded: isExploded,
    });
    return;
  }

  if (measureMode === "angle") {
    const angleDeg = computeFaceAngle(first.normal, normal);
    appendMeasurement({
      type: "angle",
      p1: first.point,
      p2: point,
      n1: first.normal,
      n2: normal,
      angleDeg,
    });
    return;
  }

  if (measureMode === "parallel") {
    const res = computeParallelClearance(first.point, first.normal, point, normal, PARALLEL_TOLERANCE_DEG);
    if (!res.parallel) {
      setMeasureStatus(
        `Faces are not parallel (${res.deviationDeg.toFixed(1)}° apart; max ${res.toleranceDeg.toFixed(1)}°). Select two parallel faces.`,
        true,
      );
      return;
    }
    appendMeasurement({
      type: "parallel",
      p1: first.point,
      p2: point,
      n1: first.normal,
      n2: normal,
      projectedPoint: res.projectedPoint,
      distanceMm: res.distance,
      exploded: isExploded,
    });
  }
}

if (measureBtn) {
  measureBtn.addEventListener("click", () => {
    measuring = measureBtn.getAttribute("aria-pressed") !== "true";
    measureBtn.setAttribute("aria-pressed", String(measuring));
    els.canvas.classList.toggle("measuring", measuring);
    if (measureTools) measureTools.hidden = !measuring;
    clearPendingPick();
    if (!measuring) {
      hideHoverReticle();
      setMeasureStatus("", false);
    } else {
      setMeasureStatus(measurePrompt(measureMode, 0), false);
    }
  });

  if (measureModeSelect) {
    measureModeSelect.addEventListener("change", () => {
      measureMode = measureModeSelect.value;
      clearPendingPick();
      if (measuring) setMeasureStatus(measurePrompt(measureMode, 0), false);
    });
  }

  if (measureUnitsGroup) {
    measureUnitsGroup.addEventListener("click", (ev) => {
      const btn = ev.target && ev.target.closest("button[data-unit]");
      if (!btn) return;
      setMeasureUnit(btn.dataset.unit);
    });
  }

  if (measureClearBtn) {
    measureClearBtn.addEventListener("click", () => clearMeasure());
  }

  let down = null;
  let hoverQueued = false;
  let lastHoverEvent = null;
  let lastHoverTime = 0;

  els.canvas.addEventListener("pointerdown", (ev) => {
    down = { x: ev.clientX, y: ev.clientY, t: performance.now(), id: ev.pointerId };
    hideHoverReticle();
  });

  els.canvas.addEventListener("pointermove", (ev) => {
    if (!measuring) return;
    // Skip hover raycasting while orbiting/dragging the camera.
    if (down || ev.buttons !== 0) {
      hideHoverReticle();
      return;
    }
    lastHoverEvent = ev;
    if (hoverQueued) return;
    hoverQueued = true;
    requestAnimationFrame(() => {
      hoverQueued = false;
      if (!measuring || down || !lastHoverEvent) return;
      const now = performance.now();
      if (now - lastHoverTime < 32) return;
      lastHoverTime = now;
      updateHoverReticle(lastHoverEvent);
    });
  });

  els.canvas.addEventListener("pointerleave", () => {
    lastHoverEvent = null;
    hideHoverReticle();
  });

  els.canvas.addEventListener("pointercancel", () => {
    down = null;
    hideHoverReticle();
  });

  els.canvas.addEventListener("pointerup", (ev) => {
    const d = down;
    down = null;
    if (!measuring || !d || d.id !== ev.pointerId) return;
    if (Math.hypot(ev.clientX - d.x, ev.clientY - d.y) > 6 || performance.now() - d.t > 500) return;
    measureAt(ev);
  });
}

// Copy a link that reopens this view: the same sample part or submarine,
// the same camera angle and the same section cut. A visitor's own file
// never leaves their device, so it has no link.
var shareSource = null;
const shareBtn = document.getElementById("share-view");
const shareMsg = document.getElementById("share-msg");
const num = (v) => Number(Number(v).toPrecision(6));
function viewLink() {
  const url = new URL(location.href.split("?")[0].split("#")[0]);
  if (shareSource.sample) url.searchParams.set("sample", shareSource.sample);
  if (shareSource.flatAssembly) url.searchParams.set("flatAssembly", shareSource.flatAssembly);
  const p = orbit.pose();
  url.searchParams.set("view", [p.az, p.pol, p.radius, ...p.target, ...p.up].map(num).join(","));
  if (sectionBtn && sectionBtn.getAttribute("aria-pressed") === "true") {
    url.searchParams.set("cut", sectionAxis.value + ":" + sectionSlider.value);
  }
  return url.toString();
}
function sayShare(text) {
  shareMsg.textContent = text;
  shareMsg.hidden = false;
}
function applySharedView() {
  const q = new URLSearchParams(location.search);
  const v = (q.get("view") || "").split(",").map(Number);
  if (shareSource && v.length === 9 && v.every(Number.isFinite) && Math.hypot(v[6], v[7], v[8]) > 0) {
    orbit.setPose({ az: v[0], pol: v[1], radius: v[2], target: v.slice(3, 6), up: v.slice(6, 9) });
  }
  const cut = /^([xyz]):(\d{1,4})$/.exec(q.get("cut") || "");
  if (shareSource && cut && sectionBtn) {
    sectionAxis.value = cut[1];
    sectionSlider.value = String(Math.min(Number(cut[2]), 1000));
    sectionBtn.setAttribute("aria-pressed", "true");
    applySection();
  }
}
if (shareBtn) {
  shareBtn.addEventListener("click", async () => {
    if (!shareSource) {
      sayShare("Links work for the sample parts and the submarine. Your own files stay on your device, so they have no link.");
      return;
    }
    const link = viewLink();
    try {
      await navigator.clipboard.writeText(link);
      sayShare("Link copied. It opens this part with this angle and cut.");
    } catch (e) {
      sayShare(link);
    }
  });
}

// Keyboard: F fit, 1-4 views, W wireframe, E edges, S section, M measure, ? the list.
const keysBtn = document.getElementById("keys-toggle");
const keysHelp = document.getElementById("keys-help");
function toggleKeys() {
  keysHelp.hidden = !keysHelp.hidden;
  keysBtn.setAttribute("aria-expanded", String(!keysHelp.hidden));
}
if (keysBtn && keysHelp) keysBtn.addEventListener("click", toggleKeys);
document.addEventListener("keydown", (ev) => {
  if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
  const tag = (ev.target && ev.target.tagName) || "";
  if (/^(INPUT|TEXTAREA|SELECT)$/.test(tag) || (ev.target && ev.target.isContentEditable)) return;
  const click = (id) => { const b = document.getElementById(id); if (b && !b.disabled && !b.hidden) b.click(); };
  switch (ev.key) {
    case "f": case "F": {
      const fit = currentFit();
      orbit.frame(fit.center, Math.max(fit.radius, 1e-6));
      break;
    }
    case "1": click("view-iso"); break;
    case "2": click("view-front"); break;
    case "3": click("view-top"); break;
    case "4": click("view-right"); break;
    case "w": case "W": click("wire-toggle"); break;
    case "e": case "E": click("edges-toggle"); break;
    case "s": case "S": click("section-toggle"); break;
    case "m": case "M": click("measure-toggle"); break;
    case "?": if (keysHelp) toggleKeys(); break;
    default: return;
  }
  ev.preventDefault();
});
