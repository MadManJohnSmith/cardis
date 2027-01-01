/* Frameless embed viewer for CARDIS.
   Initializes Three.js + WebAssembly decoder on a full-viewport canvas without
   site header, footer, drop zone, or side panels. Reads #model=, view=, proj=,
   cut=, bg=, edges=, mat=, light=, ?sample=, and ?flatAssembly=, supports
   orbit/zoom, and links back to the full viewer with the same query string and
   hash. */

import * as THREE from "./three.module.min.js";
import init, { decode_export, decode_product_structure } from "./pkg/port.js";
import { createCadOrbit } from "./cadviews.js";
import { resolveLightingPreset } from "./display_snapshot.js";
import { ingestFiles } from "./ingest.js";
import { buildS42FlatManifest, isS42Catalog } from "./submarine.js";
import {
  createFlatAssemblyCatalog,
  loadFlatAssemblyManifest,
} from "./flat_assembly_loader.js";
import { AssemblyScene, buildBufferGeometry } from "./assembly_scene.js";
import {
  applyDecodedCut,
  buildClippingPlanes,
  createSectionState,
  decodeSectionCut,
  encodeSectionCut,
} from "./section.js";
import {
  fetchRemoteModels,
  parseDisplayParams,
  parseViewerHash,
} from "./url_loader.js";

const els = {
  canvas: document.getElementById("scene"),
  status: document.getElementById("embed-status"),
  errorPanel: document.getElementById("error-panel"),
  errorClass: document.getElementById("error-class"),
  errorDetail: document.getElementById("error-detail"),
  errorNext: document.getElementById("error-next"),
  openLink: document.getElementById("open-in-cardis"),
};

const NEXT_STEPS = [
  [/^invalid-url-scheme/, "Only https:// URLs are allowed for remote models (or http://localhost and http://127.0.0.1 for local development)."],
  [/^remote-http-error/, "Check that the URL is spelled correctly and publicly reachable without authentication."],
  [/^remote-size-limit/, "The remote download exceeded the browser safety limit (128 MiB per file, 512 MiB total)."],
  [/^remote-cors-error/, "The hosting server blocked cross-origin browser requests (CORS). Configure Access-Control-Allow-Origin on the host."],
  [/^(not-catia|not-a-catpart)/, "This does not look like a CATIA V5 .CATPart or .CATProduct file."],
  [/^truncated/, "The file seems to be cut short."],
  [/^missing-(product-)?file/, "A file the assembly needs is missing."],
  [/^webgl-unavailable/, "Turn on hardware acceleration or open this page in another browser."],
];

function nextStep(cls) {
  const hit = NEXT_STEPS.find(([re]) => re.test(cls || ""));
  return hit ? hit[1] : "Open the full viewer for diagnostic details.";
}

function setStatus(text, hidden = false) {
  if (!els.status) return;
  els.status.textContent = text || "";
  els.status.hidden = hidden || !text;
}

function showError(cls, detail) {
  if (!els.errorPanel) return;
  els.errorPanel.hidden = false;
  if (els.errorClass) els.errorClass.textContent = cls || "error";
  if (els.errorDetail) els.errorDetail.textContent = detail || "";
  if (els.errorNext) els.errorNext.textContent = nextStep(cls);
  setStatus("", true);
}

function clearError() {
  if (!els.errorPanel) return;
  els.errorPanel.hidden = true;
  if (els.errorClass) els.errorClass.textContent = "";
  if (els.errorDetail) els.errorDetail.textContent = "";
  if (els.errorNext) els.errorNext.textContent = "";
}

function updateOpenInCardisLink() {
  if (!els.openLink) return;
  const target = new URL("viewer.html", window.location.href);
  target.search = window.location.search;
  target.hash = window.location.hash;
  els.openLink.href = target.toString();
}

const MATERIAL_PRESETS = Object.freeze({
  native: Object.freeze({ color: 0xd2d2ff, metalness: 0.1, roughness: 0.65 }),
  "cad-gray": Object.freeze({ color: 0xb4b4b4, metalness: 0.0, roughness: 0.8 }),
});

function isLightHexColor(hex) {
  if (typeof hex !== "string" || !/^#[0-9a-f]{6}$/i.test(hex)) return false;
  const r = parseInt(hex.slice(1, 3), 16);
  const g = parseInt(hex.slice(3, 5), 16);
  const b = parseInt(hex.slice(5, 7), 16);
  return 0.299 * r + 0.587 * g + 0.114 * b > 150;
}

function readDisplayFromLocation() {
  const hashState = parseViewerHash(window.location.hash || "");
  const query = new URLSearchParams(window.location.search || "");
  return parseDisplayParams({
    bg: hashState.bg || query.get("bg"),
    edges: hashState.edges || query.get("edges"),
    mat: hashState.mat || query.get("mat"),
    light: hashState.light || query.get("light"),
  });
}

let activeDisplay = readDisplayFromLocation();

const viewerState = {
  status: "idle",
  mode: "part",
  fileName: null,
  error: null,
  view: null,
  cut: null,
  projection: "perspective",
  display: activeDisplay,
};

let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas: els.canvas, antialias: true, alpha: true });
} catch (err) {
  showError("webgl-unavailable", String(err && err.message ? err.message : err));
  viewerState.status = "failed";
  viewerState.error = { error_class: "webgl-unavailable", detail: String(err) };
  window.viewer = viewerState;
  throw err;
}

renderer.setClearColor(0x111214, 1);
const scene = new THREE.Scene();
const perspCamera = new THREE.PerspectiveCamera(50, 1, 0.01, 1e7);
const orthoCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, -100, 100);
let camera = perspCamera;
let projectionMode = "perspective";
const hemiLight = new THREE.HemisphereLight(0xcfe6ff, 0x202a3c, 1.5);
scene.add(hemiLight);
scene.add(perspCamera);
scene.add(orthoCamera);
const key = new THREE.DirectionalLight(0xffffff, 1.8);
key.position.set(1, 2, 1.5);
camera.add(key);
camera.add(key.target);

let renderRafId = 0;
function requestRender() {
  if (renderRafId) return;
  renderRafId = requestAnimationFrame(() => {
    renderRafId = 0;
    if (els.canvas.hidden) return;
    renderer.render(scene, camera);
  });
}
els.canvas.addEventListener("webglcontextrestored", requestRender);

const orbit = createCadOrbit(camera, els.canvas, { onChange: requestRender });
const assemblyScene = new AssemblyScene(scene, {
  defaultMaterial: null,
  applyRootBasis: true,
  edgeThresholdAngle: activeDisplay.creaseAngleDeg,
  onEdgesUpdated: requestRender,
});
assemblyScene.setEdgeColor(activeDisplay.edgeColor);

let meshObject = null;
let edgesObject = null;
let hasNativeTriColors = false;
let partEdgeAngleDeg = activeDisplay.creaseAngleDeg;
let sceneBounds = null;
let wasmReadyPromise = null;

function setProjection(mode) {
  const nextMode = mode === "orthographic" ? "orthographic" : "perspective";
  if (nextMode === projectionMode) return;
  const nextCamera = nextMode === "orthographic" ? orthoCamera : perspCamera;
  nextCamera.add(key);
  nextCamera.add(key.target);
  camera = nextCamera;
  projectionMode = nextMode;
  const w = Math.max(window.innerWidth, 1);
  const h = Math.max(window.innerHeight, 1);
  const aspect = w / h;
  if (camera.isPerspectiveCamera) {
    camera.aspect = aspect;
    camera.updateProjectionMatrix();
  }
  orbit.setCamera(camera, { aspect, fov: perspCamera.fov });
  viewerState.projection = projectionMode;
  requestRender();
  publishState();
}

function applyMaterialToScene(presetName) {
  const presetKey = presetName in MATERIAL_PRESETS ? presetName : "native";
  const p = MATERIAL_PRESETS[presetKey];
  if (meshObject && meshObject.material) {
    const useVertColors = hasNativeTriColors && presetKey === "native";
    meshObject.material.color.setHex(useVertColors ? 0xffffff : p.color);
    meshObject.material.vertexColors = useVertColors;
    meshObject.material.metalness = p.metalness;
    meshObject.material.roughness = p.roughness;
    meshObject.material.needsUpdate = true;
  }
  for (const inst of assemblyScene.instances.values()) {
    inst.traverse((child) => {
      if (child.isMesh && child.material) {
        const instHasCols = !!(child.geometry && child.geometry.getAttribute("color"));
        const useInstCols = instHasCols && presetKey === "native";
        const targetColor = useInstCols ? 0xffffff : p.color;
        if (
          child.material.color.getHex() !== targetColor ||
          child.material.vertexColors !== useInstCols ||
          child.material.metalness !== p.metalness ||
          child.material.roughness !== p.roughness
        ) {
          child.material.color.setHex(targetColor);
          child.material.vertexColors = useInstCols;
          child.material.metalness = p.metalness;
          child.material.roughness = p.roughness;
          child.material.needsUpdate = true;
        }
      }
    });
  }
}

function applyDisplaySettings(display) {
  activeDisplay = display;
  viewerState.display = activeDisplay;

  // Background and theme
  const root = document.documentElement;
  if (display.transparent) {
    renderer.setClearColor(0x000000, 0);
    if (typeof renderer.setClearAlpha === "function") {
      renderer.setClearAlpha(0);
    }
    if (root) {
      root.style.setProperty("--embed-bg", "transparent");
      root.removeAttribute("data-embed-theme");
    }
  } else {
    const bgHex = display.bgColor || "#111214";
    renderer.setClearColor(bgHex, 1);
    if (typeof renderer.setClearAlpha === "function") {
      renderer.setClearAlpha(1);
    }
    if (root) {
      root.style.setProperty("--embed-bg", bgHex);
      if (isLightHexColor(bgHex)) {
        root.setAttribute("data-embed-theme", "light");
      } else {
        root.removeAttribute("data-embed-theme");
      }
    }
  }

  // Lighting
  const lighting = resolveLightingPreset(display.lightingPreset);
  hemiLight.intensity = lighting.hemiIntensity;
  key.intensity = lighting.keyIntensity;

  // Material preset
  applyMaterialToScene(display.materialPreset);

  // Crease edges
  if (edgesObject) {
    edgesObject.visible = display.showEdges;
    if (edgesObject.material && edgesObject.material.color) {
      edgesObject.material.color.set(display.edgeColor);
    }
    if (meshObject && meshObject.geometry && partEdgeAngleDeg !== display.creaseAngleDeg) {
      const nextEdges = new THREE.EdgesGeometry(meshObject.geometry, display.creaseAngleDeg);
      if (edgesObject.geometry) edgesObject.geometry.dispose();
      edgesObject.geometry = nextEdges;
      partEdgeAngleDeg = display.creaseAngleDeg;
    }
  }
  assemblyScene.setEdgeColor(display.edgeColor);
  assemblyScene.setEdgeAngle(display.creaseAngleDeg);
  assemblyScene.setEdges(display.showEdges);

  requestRender();
}

async function ensureWasmReady() {
  if (!wasmReadyPromise) {
    wasmReadyPromise = Promise.resolve()
      .then(() => init())
      .catch((err) => {
        wasmReadyPromise = null;
        throw err;
      });
  }
  return wasmReadyPromise;
}

function publishState() {
  viewerState.view = orbit.readout();
  window.viewer = viewerState;
}

function resize() {
  const w = Math.max(window.innerWidth, 1);
  const h = Math.max(window.innerHeight, 1);
  const aspect = w / h;
  renderer.setSize(w, h, false);
  renderer.setPixelRatio(window.devicePixelRatio || 1);
  perspCamera.aspect = aspect;
  perspCamera.updateProjectionMatrix();
  orbit.setAspect(aspect);
  orbit.update();
  requestRender();
}
window.addEventListener("resize", resize);

function clearScene() {
  for (const obj of [meshObject, edgesObject]) {
    if (!obj) continue;
    scene.remove(obj);
    obj.traverse((child) => {
      if (child.geometry) child.geometry.dispose();
      if (child.material) child.material.dispose();
    });
  }
  meshObject = null;
  edgesObject = null;
  hasNativeTriColors = false;
  sceneBounds = null;
  assemblyScene.clear();
  renderer.clippingPlanes = [];
  viewerState.cut = null;
  requestRender();
}

function currentFit() {
  if (viewerState.mode === "assembly") {
    return assemblyScene.computeBoundingSphere("world");
  }
  return sceneBounds || { center: new THREE.Vector3(), radius: 10 };
}

function applyViewAndCut() {
  const hashState = parseViewerHash(window.location.hash || "");
  const query = new URLSearchParams(window.location.search || "");
  const viewRaw = hashState.view || query.get("view") || "";
  const v = viewRaw.split(",").map(Number);
  if (v.length === 9 && v.every(Number.isFinite) && Math.hypot(v[6], v[7], v[8]) > 0) {
    orbit.setPose({ az: v[0], pol: v[1], radius: v[2], target: v.slice(3, 6), up: v.slice(6, 9) });
  }
  const projRaw = (hashState.proj || query.get("proj") || "").trim().toLowerCase();
  if (projRaw === "ortho" || projRaw === "orthographic") {
    setProjection("orthographic");
  } else {
    setProjection("perspective");
  }
  const cutRaw = hashState.cut || query.get("cut") || "";
  const decodedCut = decodeSectionCut(cutRaw);
  if (decodedCut) {
    const fit = currentFit();
    const cutState = createSectionState();
    applyDecodedCut(cutState, decodedCut);
    renderer.clippingPlanes = buildClippingPlanes(cutState, fit, THREE);
    viewerState.cut = encodeSectionCut(cutState) || null;
  } else {
    renderer.clippingPlanes = [];
    viewerState.cut = null;
  }
  applyDisplaySettings(readDisplayFromLocation());
  requestRender();
  publishState();
}

function renderPartGeometry(vertices, triangles, triColors = null) {
  const geometry = buildBufferGeometry(vertices, triangles, triColors);
  hasNativeTriColors = !!geometry.getAttribute("color");
  const preset = MATERIAL_PRESETS[activeDisplay.materialPreset] || MATERIAL_PRESETS.native;
  const useVertColors = hasNativeTriColors && activeDisplay.materialPreset === "native";
  const material = new THREE.MeshStandardMaterial({
    color: useVertColors ? 0xffffff : preset.color,
    vertexColors: useVertColors,
    metalness: preset.metalness,
    roughness: preset.roughness,
    side: THREE.DoubleSide,
  });
  meshObject = new THREE.Mesh(geometry, material);
  scene.add(meshObject);

  partEdgeAngleDeg = activeDisplay.creaseAngleDeg;
  const edgesGeometry = new THREE.EdgesGeometry(geometry, partEdgeAngleDeg);
  edgesObject = new THREE.LineSegments(
    edgesGeometry,
    new THREE.LineBasicMaterial({ color: activeDisplay.edgeColor, transparent: true, opacity: 0.85 }),
  );
  edgesObject.visible = activeDisplay.showEdges;
  scene.add(edgesObject);

  geometry.computeBoundingSphere();
  const sphere = geometry.boundingSphere;
  sceneBounds = {
    center: sphere.center.clone(),
    radius: Math.max(sphere.radius, 1e-6),
  };
  orbit.setMode("part");
  orbit.setPreset("iso", sceneBounds);
  requestRender();
}

async function loadPartFile(file) {
  clearScene();
  clearError();
  viewerState.mode = "part";
  viewerState.status = "decoding";
  viewerState.fileName = file.name;
  setStatus(`Decoding ${file.name}…`);
  await ensureWasmReady();
  const bytes = new Uint8Array(await file.arrayBuffer());
  const decoded = decode_export(bytes);
  if (!decoded || decoded.triangles.length === 0) {
    throw { error_class: "empty-mesh", detail: "The file carries no drawable surface." };
  }
  renderPartGeometry(decoded.vertices, decoded.triangles, decoded.triColors || null);
  els.canvas.hidden = false;
  viewerState.status = "loaded";
  setStatus("", true);
  publishState();
  resize();
}

async function loadUploadedFiles(files) {
  if (files.length === 1 && files[0].name.toLowerCase().endsWith(".catpart")) {
    await loadPartFile(files[0]);
    return;
  }
  const result = await ingestFiles(files);
  if (isS42Catalog(result.catalog)) {
    const manifest = buildS42FlatManifest(result.catalog);
    await loadAssemblyDoc(manifest, result.catalog, manifest.title);
    return;
  }
  if (result.hasRootProduct && result.rootProduct) {
    await ensureWasmReady();
    const bytes = await result.rootProduct.getBytes();
    const doc = decode_product_structure(bytes);
    await loadAssemblyDoc(doc, result.catalog, result.rootProduct.name);
    return;
  }
  if (result.partsCount > 0 && result.productsCount === 0) {
    const firstPart = result.catalog.getParts()[0];
    const bytes = await firstPart.getBytes();
    await loadPartFile(new File([bytes], firstPart.name));
    return;
  }
  throw { error_class: "missing-product-file", detail: "No .CATProduct or .CATPart file found." };
}

async function loadAssemblyDoc(doc, catalog, title) {
  clearScene();
  clearError();
  viewerState.mode = "assembly";
  viewerState.status = "decoding";
  viewerState.fileName = title || "assembly";
  orbit.setMode("assembly");
  setStatus(`Decoding ${viewerState.fileName}…`);
  await ensureWasmReady();
  await assemblyScene.loadAssembly(doc, catalog, {
    decodeExport: decode_export,
    orbit,
    autoFrame: true,
  });
  const sphere = assemblyScene.computeBoundingSphere("world");
  orbit.setPreset("iso", {
    center: sphere.center,
    radius: Math.max(sphere.radius, 1e-6),
  });
  els.canvas.hidden = false;
  viewerState.status = "loaded";
  setStatus("", true);
  publishState();
  resize();
}

async function loadFlatAssembly(manifestPath) {
  clearScene();
  clearError();
  setStatus("Loading assembly preview…");
  const { manifestUrl, manifest } = await loadFlatAssemblyManifest({
    manifestPath,
    baseUrl: window.location.href,
    origin: window.location.origin,
  });

  const { catalog, dispose } = createFlatAssemblyCatalog({
    manifest,
    manifestUrl,
    buildGeometry: buildBufferGeometry,
  });
  try {
    viewerState.mode = "assembly";
    viewerState.status = "decoding";
    viewerState.fileName = manifest.title || "flat assembly";
    orbit.setMode("assembly");
    if (manifest.instances.some((r) => typeof r?.source_url === "string")) {
      await ensureWasmReady();
    }
    await assemblyScene.loadAssembly(manifest, catalog, {
      decodeExport: decode_export,
      orbit,
      autoFrame: true,
      onProgress: ({ completed, total }) => {
        const pct = Math.floor((completed / total) * 100);
        setStatus(`Loading preview: ${completed}/${total} (${pct}%)…`);
        requestRender();
      },
    });
  } finally {
    dispose();
  }
  const sphere = assemblyScene.computeBoundingSphere("world");
  orbit.setPreset("iso", {
    center: sphere.center,
    radius: Math.max(sphere.radius, 1e-6),
  });
  els.canvas.hidden = false;
  viewerState.status = "loaded";
  setStatus("", true);
  publishState();
  resize();
}

let bootSeq = 0; // a newer hashchange wins over a slower fetch

async function bootFromLocation() {
  const seq = ++bootSeq;
  updateOpenInCardisLink();
  applyDisplaySettings(readDisplayFromLocation());
  const hashState = parseViewerHash(window.location.hash || "");
  const query = new URLSearchParams(window.location.search || "");
  try {
    if (hashState.models.length > 0) {
      setStatus(hashState.models.length === 1 ? "Fetching remote model…" : `Fetching ${hashState.models.length} remote files…`);
      const fetched = await fetchRemoteModels(hashState.models);
      if (seq !== bootSeq) return;
      await loadUploadedFiles(fetched.files);
      applyViewAndCut();
      return;
    }
    const flatPath = query.get("flatAssembly");
    if (flatPath) {
      await loadFlatAssembly(flatPath);
      applyViewAndCut();
      return;
    }
    const sample = query.get("sample");
    if (sample && /^[a-z0-9-]+\.sample$/.test(sample)) {
      setStatus("Loading sample…");
      const url = new URL(`samples/${sample}`, import.meta.url);
      const res = await fetch(url);
      if (!res.ok) {
        throw { error_class: "remote-http-error", detail: `Sample fetch failed: HTTP ${res.status}` };
      }
      const name = sample.replace(/\.sample$/, ".CATPart");
      await loadPartFile(new File([await res.arrayBuffer()], name));
      applyViewAndCut();
      return;
    }
    showError("no-model", "No model URL was provided. Pass #model=<https-url>, ?sample=..., or ?flatAssembly=...");
    viewerState.status = "failed";
    publishState();
  } catch (err) {
    if (seq !== bootSeq) return;
    clearScene();
    els.canvas.hidden = true;
    const errorClass = (err && err.error_class) || "embed-load-error";
    const detail = (err && err.detail) || (err && err.message) || String(err);
    viewerState.status = "failed";
    viewerState.error = { error_class: errorClass, detail };
    showError(errorClass, detail);
    publishState();
  }
}

resize();
bootFromLocation();
window.addEventListener("hashchange", () => {
  bootFromLocation();
});
