/* Frameless embed viewer for CARDIS.
   Initializes Three.js + WebAssembly decoder on a full-viewport canvas without
   site header, footer, drop zone, or side panels. Reads #model=, view=, cut=,
   ?sample=, and ?flatAssembly=, supports orbit/zoom, and links back to the
   full viewer with the same query string and hash. */

import * as THREE from "./three.module.min.js";
import init, { decode_export, decode_product_structure } from "./pkg/port.js";
import { createCadOrbit } from "./cadviews.js";
import { ingestFiles } from "./ingest.js";
import { buildS42FlatManifest, isS42Catalog } from "./submarine.js";
import { AssemblyScene, buildBufferGeometry } from "./assembly_scene.js";
import {
  applyDecodedCut,
  buildClippingPlanes,
  createSectionState,
  decodeSectionCut,
  encodeSectionCut,
} from "./section.js";
import {
  buildViewerHash,
  fetchRemoteModels,
  formatViewPose,
  parseViewerHash,
} from "./url_loader.js";

const els = {
  canvas: document.getElementById("scene"),
  status: document.getElementById("embed-status"),
  errorWrap: document.getElementById("error-wrap"),
  errorPanel: document.getElementById("error-panel"),
  errorTitle: document.getElementById("error-title"),
  errorDetail: document.getElementById("error-detail"),
  retryBtn: document.getElementById("embed-retry-btn"),
  openFullLink: document.getElementById("embed-open-full-link"),
  resetViewBtn: document.getElementById("reset-view"),
  openLink: document.getElementById("open-in-cardis"),
};

const EMBED_BG_DARK = 0x141517;
const EMBED_BG_LIGHT = 0xf4f5f7;

function resolveTheme() {
  const query = new URLSearchParams(window.location.search || "");
  let raw = (query.get("theme") || "").trim().toLowerCase();
  if (!raw) {
    const hash = window.location.hash || "";
    const m = /(?:^|[#&$])theme=([^&$]+)/i.exec(hash);
    if (m) {
      try {
        raw = decodeURIComponent(m[1]).trim().toLowerCase();
      } catch {
        raw = m[1].trim().toLowerCase();
      }
    }
  }
  return raw === "light" ? "light" : "dark";
}

function applyTheme(theme) {
  if (document.documentElement) {
    if (theme === "light") {
      document.documentElement.dataset.theme = "light";
    } else {
      delete document.documentElement.dataset.theme;
    }
  }
  if (renderer) {
    renderer.setClearColor(theme === "light" ? EMBED_BG_LIGHT : EMBED_BG_DARK);
  }
  viewerState.theme = theme;
}

function describeEmbedError(cls, detail) {
  const code = String(cls || "");
  if (/^no-model/.test(code)) {
    return {
      title: "No model specified",
      message: "Provide a public HTTPS model link in #model=, or use ?sample= or ?flatAssembly= to load a 3D model.",
    };
  }
  if (/^invalid-url-scheme/.test(code)) {
    return {
      title: "Could not load remote model",
      message: "The model link could not be reached or uses an unsupported protocol. Only public HTTPS links are allowed for embedded models.",
    };
  }
  if (/^remote-http-error/.test(code)) {
    const statusMatch = /HTTP\s+(\d{3})/i.exec(detail || "");
    const statusNote = statusMatch ? ` (HTTP ${statusMatch[1]})` : "";
    return {
      title: "Could not load remote model",
      message: `The remote server could not return this model${statusNote}. Check that the link is spelled correctly and publicly reachable without authentication.`,
    };
  }
  if (/^remote-cors-error/.test(code)) {
    return {
      title: "Could not load remote model",
      message: "The hosting server blocked cross-origin browser access (CORS) or the network request failed. Check your connection or host CORS settings and try again.",
    };
  }
  if (/^remote-size-limit/.test(code)) {
    return {
      title: "Model exceeds size limit",
      message: "This remote model exceeds the browser safety limit (128 MiB per file, 512 MiB total).",
    };
  }
  if (/^(not-catia|not-a-catpart)/.test(code)) {
    return {
      title: "Unsupported file format",
      message: "This file does not appear to be a CATIA V5 .CATPart or .CATProduct model.",
    };
  }
  if (/^empty-mesh/.test(code)) {
    return {
      title: "No 3D surface found",
      message: "The file decoded without any drawable 3D surface geometry.",
    };
  }
  if (/^truncated/.test(code)) {
    return {
      title: "Incomplete model file",
      message: "The model file appears to be truncated or incomplete.",
    };
  }
  if (/^missing-(product-)?file/.test(code)) {
    return {
      title: "Missing assembly file",
      message: "A required file for this assembly is missing.",
    };
  }
  if (/^webgl-unavailable/.test(code)) {
    return {
      title: "3D graphics unavailable",
      message: "WebGL could not be initialized. Enable hardware acceleration or open this page in another browser.",
    };
  }
  return {
    title: "Could not load model",
    message: detail || "Open the full viewer for diagnostic details.",
  };
}

function setStatus(text, hidden = false) {
  if (!els.status) return;
  els.status.textContent = text || "";
  els.status.hidden = hidden || !text;
}

function showError(cls, detail) {
  if (!els.errorPanel) return;
  const { title, message } = describeEmbedError(cls, detail);
  if (els.errorWrap) els.errorWrap.hidden = false;
  els.errorPanel.hidden = false;
  els.errorPanel.dataset.errorClass = cls || "error";
  if (els.errorTitle) els.errorTitle.textContent = title;
  if (els.errorDetail) els.errorDetail.textContent = message;
  setStatus("", true);
}

function clearError() {
  if (!els.errorPanel) return;
  if (els.errorWrap) els.errorWrap.hidden = true;
  els.errorPanel.hidden = true;
  delete els.errorPanel.dataset.errorClass;
  if (els.errorDetail) els.errorDetail.textContent = "";
}

function buildOpenInCardisHref() {
  const target = new URL("viewer.html", window.location.href);
  const query = new URLSearchParams(window.location.search || "");
  query.delete("theme");
  const hashState = parseViewerHash(window.location.hash || "");
  const isLoaded = viewerState.status === "loaded" && typeof orbit !== "undefined";
  const viewStr = isLoaded ? formatViewPose(orbit.pose()) : null;
  const projStr = isLoaded
    ? (projectionMode === "orthographic" ? "ortho" : null)
    : (hashState.proj || query.get("proj") || null);
  const cutStr = isLoaded ? viewerState.cut : (hashState.cut || query.get("cut") || null);

  if (hashState.models.length > 0) {
    target.search = query.toString() ? `?${query.toString()}` : "";
    target.hash = buildViewerHash({
      models: hashState.models,
      view: viewStr || hashState.view,
      proj: projStr,
      cut: cutStr,
    });
    return target.toString();
  }

  if (viewStr) {
    query.set("view", viewStr);
  }
  if (projStr) {
    query.set("proj", projStr);
  } else if (isLoaded) {
    query.delete("proj");
  }
  if (cutStr) {
    query.set("cut", cutStr);
  } else if (isLoaded) {
    query.delete("cut");
  }
  const qs = query.toString();
  target.search = qs ? `?${qs}` : "";
  target.hash = "";
  return target.toString();
}

function updateOpenInCardisLink() {
  const href = buildOpenInCardisHref();
  if (els.openLink) els.openLink.href = href;
  if (els.openFullLink) els.openFullLink.href = href;
}

const viewerState = {
  status: "idle",
  mode: "part",
  fileName: null,
  error: null,
  view: null,
  cut: null,
  projection: "perspective",
  theme: "dark",
};

let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas: els.canvas, antialias: true });
} catch (err) {
  applyTheme(resolveTheme());
  showError("webgl-unavailable", String(err && err.message ? err.message : err));
  viewerState.status = "failed";
  viewerState.error = { error_class: "webgl-unavailable", detail: String(err) };
  window.viewer = viewerState;
  throw err;
}

applyTheme(resolveTheme());
const scene = new THREE.Scene();
const perspCamera = new THREE.PerspectiveCamera(50, 1, 0.01, 1e7);
const orthoCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, -100, 100);
let camera = perspCamera;
let projectionMode = "perspective";
scene.add(new THREE.HemisphereLight(0xcfe6ff, 0x202a3c, 1.5));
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

const orbit = createCadOrbit(camera, els.canvas, {
  onChange: () => {
    requestRender();
    publishState();
    updateOpenInCardisLink();
  },
});
const assemblyScene = new AssemblyScene(scene, { defaultMaterial: null, applyRootBasis: true });

let meshObject = null;
let edgesObject = null;
let sceneBounds = null;
let initialViewSnapshot = null;
let wasmReadyPromise = null;

function setProjection(mode) {
  const nextMode = mode === "orthographic" ? "orthographic" : "perspective";
  if (nextMode === projectionMode) return;
  const nextCamera = nextMode === "orthographic" ? orthoCamera : perspCamera;
  nextCamera.add(key);
  nextCamera.add(key.target);
  camera = nextCamera;
  projectionMode = nextMode;
  viewerState.projection = projectionMode;
  const w = Math.max(window.innerWidth, 1);
  const h = Math.max(window.innerHeight, 1);
  const aspect = w / h;
  perspCamera.aspect = aspect;
  perspCamera.updateProjectionMatrix();
  orbit.setCamera(camera, { aspect, fov: perspCamera.fov });
  requestRender();
  publishState();
  updateOpenInCardisLink();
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

function captureInitialViewSnapshot(customPose = null) {
  const pose = customPose || orbit.pose();
  initialViewSnapshot = {
    hasCustomPose: Boolean(customPose),
    pose: {
      az: pose.az,
      pol: pose.pol,
      radius: pose.radius,
      target: [...pose.target],
      up: [...pose.up],
    },
    projection: projectionMode,
  };
}

function resetView() {
  if (viewerState.status !== "loaded") return;
  if (initialViewSnapshot) {
    setProjection(initialViewSnapshot.projection);
    if (initialViewSnapshot.hasCustomPose) {
      orbit.setPose(initialViewSnapshot.pose);
    } else {
      orbit.setPreset("iso", currentFit());
    }
  } else {
    orbit.setPreset("iso", currentFit());
  }
  requestRender();
  publishState();
  updateOpenInCardisLink();
}

function applyViewAndCut() {
  const hashState = parseViewerHash(window.location.hash || "");
  const query = new URLSearchParams(window.location.search || "");
  const projRaw = (hashState.proj || query.get("proj") || "").trim().toLowerCase();
  if (projRaw === "ortho" || projRaw === "orthographic") {
    setProjection("orthographic");
  } else {
    setProjection("perspective");
  }
  const viewRaw = hashState.view || query.get("view") || "";
  const v = viewRaw.split(",").map(Number);
  let customPose = null;
  if (v.length === 9 && v.every(Number.isFinite) && Math.hypot(v[6], v[7], v[8]) > 0) {
    customPose = { az: v[0], pol: v[1], radius: v[2], target: v.slice(3, 6), up: v.slice(6, 9) };
    orbit.setPose(customPose);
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
  captureInitialViewSnapshot(customPose);
  requestRender();
  publishState();
  updateOpenInCardisLink();
}

function renderPartGeometry(vertices, triangles, triColors = null) {
  const geometry = buildBufferGeometry(vertices, triangles, triColors);
  const useVertColors = !!geometry.getAttribute("color");
  const material = new THREE.MeshStandardMaterial({
    color: useVertColors ? 0xffffff : 0xd2d2ff,
    vertexColors: useVertColors,
    metalness: 0.1,
    roughness: 0.65,
    side: THREE.DoubleSide,
  });
  meshObject = new THREE.Mesh(geometry, material);
  scene.add(meshObject);

  const edgesGeometry = new THREE.EdgesGeometry(geometry, 28);
  edgesObject = new THREE.LineSegments(
    edgesGeometry,
    new THREE.LineBasicMaterial({ color: 0x1c1d20, transparent: true, opacity: 0.85 }),
  );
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
  const manifestUrl = new URL(manifestPath, window.location.href);
  if (manifestUrl.origin !== window.location.origin) {
    throw { error_class: "flat-assembly-error", detail: "flat assembly manifest must be same-origin" };
  }
  setStatus("Loading assembly preview…");
  const response = await fetch(manifestUrl);
  if (!response.ok) {
    throw { error_class: "remote-http-error", detail: `Manifest fetch failed: HTTP ${response.status}` };
  }
  const manifest = await response.json();
  if (
    manifest.schema !== "catpart-viewer-flat-assembly-v1" ||
    manifest.coordinate_frame !== "mesh-assembly-world" ||
    !Array.isArray(manifest.instances) || manifest.instances.length === 0
  ) {
    throw { error_class: "flat-assembly-error", detail: "Invalid flat assembly manifest." };
  }

  const meshPackInfo = new Map();
  for (const pack of Array.isArray(manifest.mesh_packs) ? manifest.mesh_packs : []) {
    if (typeof pack?.url === "string" && typeof pack.sha256 === "string") {
      meshPackInfo.set(new URL(pack.url, manifestUrl).href, {
        sha256: pack.sha256.toLowerCase(),
        compression: pack.compression,
      });
    }
  }
  const meshPackBuffers = new Map();
  function readMeshPack(meshUrl) {
    if (meshUrl.origin !== manifestUrl.origin) {
      throw { error_class: "flat-assembly-error", detail: "flat assembly mesh must be same-origin" };
    }
    let promise = meshPackBuffers.get(meshUrl.href);
    if (!promise) {
      promise = (async () => {
        const res = await fetch(meshUrl);
        if (!res.ok) throw new Error(`mesh pack fetch failed: ${res.status}`);
        const compressed = await res.arrayBuffer();
        const info = meshPackInfo.get(meshUrl.href);
        if (info?.sha256) {
          const digest = await crypto.subtle.digest("SHA-256", compressed);
          const hex = Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
          if (hex !== info.sha256) throw new Error("mesh package checksum mismatch");
        }
        if (info?.compression === "gzip") {
          const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream("gzip"));
          return new Response(stream).arrayBuffer();
        }
        return compressed;
      })();
      meshPackBuffers.set(meshUrl.href, promise);
    }
    return promise;
  }

  const entries = new Map();
  for (const record of manifest.instances) {
    entries.set(record.part_number, {
      ...(typeof record.source_url === "string" ? {
        getBytes: async () => {
          const u = new URL(record.source_url, manifestUrl);
          if (u.origin !== manifestUrl.origin) throw new Error("same-origin required");
          const r = await fetch(u);
          if (!r.ok) throw new Error(`part fetch failed: ${r.status}`);
          return new Uint8Array(await r.arrayBuffer());
        },
      } : {}),
      ...(typeof record.mesh_url === "string" ? {
        getGeometry: async () => {
          const meshUrl = new URL(record.mesh_url, manifestUrl);
          const vertexBytes = record.vertex_count * 3 * Float32Array.BYTES_PER_ELEMENT;
          const indexBytes = record.triangle_count * 3 * Uint32Array.BYTES_PER_ELEMENT;
          let buf;
          let baseOffset = 0;
          if (record.mesh_offset !== undefined) {
            buf = await readMeshPack(meshUrl);
            baseOffset = record.mesh_offset;
          } else {
            const r = await fetch(meshUrl);
            if (!r.ok) throw new Error(`mesh fetch failed: ${r.status}`);
            buf = await r.arrayBuffer();
          }
          const vOff = baseOffset;
          const iOff = baseOffset + vertexBytes;
          const vertices = vOff % 4 === 0
            ? new Float32Array(buf, vOff, record.vertex_count * 3)
            : new Float32Array(buf.slice(vOff, vOff + vertexBytes));
          const triangles = iOff % 4 === 0
            ? new Uint32Array(buf, iOff, record.triangle_count * 3)
            : new Uint32Array(buf.slice(iOff, iOff + indexBytes));
          return {
            geometry: buildBufferGeometry(vertices, triangles),
            summary: { vertex_count: record.vertex_count, triangle_count: record.triangle_count },
          };
        },
      } : {}),
    });
  }

  const catalog = { resolvePart: (name) => entries.get(name) || null };
  viewerState.mode = "assembly";
  viewerState.status = "decoding";
  viewerState.fileName = manifest.title || "flat assembly";
  orbit.setMode("assembly");
  if (manifest.instances.some((r) => typeof r?.source_url === "string")) {
    await ensureWasmReady();
  }
  try {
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
    meshPackBuffers.clear();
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
  applyTheme(resolveTheme());
  clearError();
  updateOpenInCardisLink();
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
    viewerState.error = { error_class: "no-model", detail: "No model URL was provided." };
    publishState();
    updateOpenInCardisLink();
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
    updateOpenInCardisLink();
  }
}

if (els.retryBtn) {
  els.retryBtn.addEventListener("click", () => {
    bootFromLocation();
  });
}
if (els.resetViewBtn) {
  els.resetViewBtn.addEventListener("click", () => {
    resetView();
  });
}
window.addEventListener("keydown", (ev) => {
  if (ev.defaultPrevented || ev.ctrlKey || ev.metaKey || ev.altKey) return;
  const tag = ev.target && ev.target.tagName ? ev.target.tagName.toUpperCase() : "";
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || ev.target?.isContentEditable) return;
  if (ev.key === "r" || ev.key === "R") {
    resetView();
  }
});

resize();
bootFromLocation();
window.addEventListener("hashchange", () => {
  bootFromLocation();
});
