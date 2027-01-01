/* Interactive 3D corner orientation view cube and toggleable world-origin
   XYZ axes triad.

   Pure ES module over the pinned three.js module and cadviews.js — zero
   external dependencies and node-testable without a DOM (canvas textures
   are created only when document.createElement is available). */

import * as THREE from "./three.module.min.js";
import {
  CATIA_VIEW_PRESETS,
  catiaToWorld,
  normalizeUpVector,
  upAxisBasisQuaternion,
} from "./cadviews.js";

export const GIZMO_SIZE_PX = 96;
export const GIZMO_MARGIN_PX = 12;
export const CUBE_FACES = ["front", "back", "top", "bottom", "right", "left"];

const CUBE_SIZE = 1.15;
const CUBE_HALF = CUBE_SIZE / 2;
const GIZMO_CAMERA_DIST = 6;
const GIZMO_FRUSTUM_HALF = 1.45;

const FACE_STYLE = {
  top: { label: "TOP", bg: "#d2daf0", hover: "#e8eeff" },
  bottom: { label: "BOTTOM", bg: "#7986a6", hover: "#99a8cc" },
  front: { label: "FRONT", bg: "#a9b6d6", hover: "#c7d3f0" },
  back: { label: "BACK", bg: "#96a4c7", hover: "#b8c6e6" },
  right: { label: "RIGHT", bg: "#8492b5", hover: "#a8b7db" },
  left: { label: "LEFT", bg: "#909ec2", hover: "#b2c0e3" },
};

const AXIS_DEFS = [
  { name: "X", dir: [1, 0, 0], colorHex: 0xef4444, colorCss: "#ef4444" },
  { name: "Y", dir: [0, 1, 0], colorHex: 0x22c55e, colorCss: "#22c55e" },
  { name: "Z", dir: [0, 0, 1], colorHex: 0x3b82f6, colorCss: "#3b82f6" },
];

function normalizeMode(mode) {
  return mode === "assembly" ? "assembly" : "part";
}

function makeFaceTexture(label, bgColor) {
  if (typeof document === "undefined" || typeof document.createElement !== "function") {
    return null;
  }
  const canvas = document.createElement("canvas");
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext && canvas.getContext("2d");
  if (!ctx) return null;

  ctx.fillStyle = bgColor;
  ctx.fillRect(0, 0, 128, 128);

  // Subtle beveled border matching the approved mockup.
  ctx.strokeStyle = "#1e2433";
  ctx.lineWidth = 5;
  ctx.strokeRect(2.5, 2.5, 123, 123);

  ctx.fillStyle = "#141824";
  ctx.font = "700 24px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(label, 64, 65);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  tex.needsUpdate = true;
  return tex;
}

function makeAxisLabelSprite(text, colorCss, scale = 0.28) {
  if (typeof document === "undefined" || typeof document.createElement !== "function") {
    return null;
  }
  const canvas = document.createElement("canvas");
  canvas.width = 64;
  canvas.height = 64;
  const ctx = canvas.getContext && canvas.getContext("2d");
  if (!ctx) return null;

  ctx.clearRect(0, 0, 64, 64);
  ctx.font = "700 40px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.lineWidth = 6;
  ctx.strokeStyle = "rgba(14, 16, 21, 0.85)";
  ctx.strokeText(text, 32, 34);
  ctx.fillStyle = colorCss;
  ctx.fillText(text, 32, 34);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  const mat = new THREE.SpriteMaterial({
    map: tex,
    transparent: true,
    depthTest: false,
    depthWrite: false,
  });
  const sprite = new THREE.Sprite(mat);
  sprite.scale.set(scale, scale, 1);
  return sprite;
}

/* Compute the bottom-left scissor / viewport rect in CSS pixels so the
   WebGL gizmo pass aligns with the #gizmo-overlay DOM element on both
   standard and high-DPI displays (Three.js multiplies by pixelRatio). */
export function getGizmoViewportRect(viewportWidth, viewportHeight, opts = {}) {
  const size = opts.sizePx === undefined ? GIZMO_SIZE_PX : opts.sizePx;
  const margin = opts.marginPx === undefined ? GIZMO_MARGIN_PX : opts.marginPx;
  const w = Math.max(0, Math.floor(viewportWidth));
  const h = Math.max(0, Math.floor(viewportHeight));
  const maxDim = Math.max(0, Math.min(w, h) - margin * 2);
  const dim = Math.min(size, maxDim > 0 ? maxDim : Math.min(w, h));
  const pad = Math.min(margin, Math.max(0, Math.floor((Math.min(w, h) - dim) / 2)));
  return { x: pad, y: pad, width: dim, height: dim };
}

/* Create the secondary Three.js scene and orthographic camera holding
   the 6-face orientation cube and RGB X/Y/Z stems. */
export function createOrientationGizmo(opts = {}) {
  let mode = normalizeMode(opts.mode);
  let upAxisOverride = normalizeUpVector(opts.upAxis);
  const gizmoScene = new THREE.Scene();
  const gizmoCamera = new THREE.OrthographicCamera(
    -GIZMO_FRUSTUM_HALF,
    GIZMO_FRUSTUM_HALF,
    GIZMO_FRUSTUM_HALF,
    -GIZMO_FRUSTUM_HALF,
    0.1,
    20,
  );
  gizmoCamera.position.set(0, 0, GIZMO_CAMERA_DIST);
  gizmoCamera.lookAt(0, 0, 0);

  const root = new THREE.Group();
  root.name = "orientation-gizmo-root";
  gizmoScene.add(root);

  const faceMeshes = [];
  const faceMaterials = new Map();
  const disposables = [];

  for (const presetName of CUBE_FACES) {
    const preset = CATIA_VIEW_PRESETS[presetName];
    const style = FACE_STYLE[presetName];
    const normalTex = makeFaceTexture(style.label, style.bg);
    const hoverTex = makeFaceTexture(style.label, style.hover);
    if (normalTex) disposables.push(normalTex);
    if (hoverTex) disposables.push(hoverTex);

    const normalMat = new THREE.MeshBasicMaterial({
      color: normalTex ? 0xffffff : new THREE.Color(style.bg),
      map: normalTex || null,
    });
    const hoverMat = new THREE.MeshBasicMaterial({
      color: hoverTex ? 0xffffff : new THREE.Color(style.hover),
      map: hoverTex || null,
    });
    disposables.push(normalMat, hoverMat);
    faceMaterials.set(presetName, { normal: normalMat, hover: hoverMat });

    const geom = new THREE.PlaneGeometry(CUBE_SIZE, CUBE_SIZE);
    disposables.push(geom);
    const mesh = new THREE.Mesh(geom, normalMat);
    mesh.name = `cube-face-${presetName}`;
    mesh.userData = { preset: presetName, label: style.label };

    const zAxis = new THREE.Vector3(...preset.dir).normalize();
    const yAxis = new THREE.Vector3(...preset.up).normalize();
    const xAxis = new THREE.Vector3().crossVectors(yAxis, zAxis).normalize();
    const basis = new THREE.Matrix4().makeBasis(xAxis, yAxis, zAxis);
    mesh.quaternion.setFromRotationMatrix(basis);
    mesh.position.copy(zAxis).multiplyScalar(CUBE_HALF);

    root.add(mesh);
    faceMeshes.push(mesh);
  }

  // Crisp outer edges around the cube.
  const boxGeom = new THREE.BoxGeometry(CUBE_SIZE, CUBE_SIZE, CUBE_SIZE);
  const edgesGeom = new THREE.EdgesGeometry(boxGeom);
  boxGeom.dispose();
  const edgesMat = new THREE.LineBasicMaterial({ color: 0x1e2433 });
  disposables.push(edgesGeom, edgesMat);
  const cubeEdges = new THREE.LineSegments(edgesGeom, edgesMat);
  cubeEdges.name = "cube-edges";
  root.add(cubeEdges);

  // Short color-coded X/Y/Z stems emanating from the negative cube corner.
  const stemOrigin = new THREE.Vector3(-CUBE_HALF - 0.04, -CUBE_HALF - 0.04, -CUBE_HALF - 0.04);
  const stemLength = CUBE_SIZE + 0.34;
  for (const axis of AXIS_DEFS) {
    const end = stemOrigin.clone().addScaledVector(new THREE.Vector3(...axis.dir), stemLength);
    const lineGeom = new THREE.BufferGeometry().setFromPoints([stemOrigin, end]);
    const lineMat = new THREE.LineBasicMaterial({ color: axis.colorHex });
    disposables.push(lineGeom, lineMat);
    const line = new THREE.Line(lineGeom, lineMat);
    line.name = `gizmo-axis-${axis.name.toLowerCase()}`;
    line.userData = { axis: axis.name, catiaDir: axis.dir.slice() };
    root.add(line);

    const tipPos = stemOrigin.clone().addScaledVector(new THREE.Vector3(...axis.dir), stemLength + 0.17);
    const label = makeAxisLabelSprite(axis.name, axis.colorCss, 0.34);
    if (label) {
      label.position.copy(tipPos);
      label.name = `gizmo-axis-label-${axis.name.toLowerCase()}`;
      if (label.material.map) disposables.push(label.material.map);
      disposables.push(label.material);
      root.add(label);
    }
  }

  let hoveredFace = null;
  const raycaster = new THREE.Raycaster();

  function applyOrientation() {
    root.quaternion.copy(upAxisBasisQuaternion(upAxisOverride, mode));
    root.updateMatrixWorld(true);
  }
  applyOrientation();

  function setMode(nextMode) {
    mode = normalizeMode(nextMode);
    applyOrientation();
  }

  function setUpAxis(nextUpAxis) {
    upAxisOverride = normalizeUpVector(nextUpAxis);
    applyOrientation();
  }

  function getUpAxis() {
    root.updateMatrixWorld(true);
    return new THREE.Vector3(0, 0, 1).applyQuaternion(root.quaternion).normalize();
  }

  function syncFromCamera(mainCamera) {
    gizmoCamera.quaternion.copy(mainCamera.quaternion);
    gizmoCamera.position
      .set(0, 0, GIZMO_CAMERA_DIST)
      .applyQuaternion(mainCamera.quaternion);
    gizmoCamera.updateMatrixWorld(true);
  }

  function hitTestFace(ndcX, ndcY) {
    gizmoScene.updateMatrixWorld(true);
    gizmoCamera.updateMatrixWorld(true);
    raycaster.setFromCamera(new THREE.Vector2(ndcX, ndcY), gizmoCamera);
    const hits = raycaster.intersectObjects(faceMeshes, false);
    if (!hits.length) return null;
    return hits[0].object.userData.preset || null;
  }

  function setHoverFace(presetName) {
    const next = presetName && faceMaterials.has(presetName) ? presetName : null;
    if (next === hoveredFace) return false;
    if (hoveredFace) {
      const prevMesh = faceMeshes.find((m) => m.userData.preset === hoveredFace);
      if (prevMesh) prevMesh.material = faceMaterials.get(hoveredFace).normal;
    }
    hoveredFace = next;
    if (hoveredFace) {
      const nextMesh = faceMeshes.find((m) => m.userData.preset === hoveredFace);
      if (nextMesh) nextMesh.material = faceMaterials.get(hoveredFace).hover;
    }
    return true;
  }

  function getFaceWorldNormal(presetName) {
    const mesh = faceMeshes.find((m) => m.userData.preset === presetName);
    if (!mesh) throw new Error(`unknown cube face: ${presetName}`);
    root.updateMatrixWorld(true);
    return new THREE.Vector3(0, 0, 1).applyQuaternion(mesh.getWorldQuaternion(new THREE.Quaternion())).normalize();
  }

  function dispose() {
    for (const item of disposables) {
      if (item && typeof item.dispose === "function") item.dispose();
    }
  }

  return {
    scene: gizmoScene,
    camera: gizmoCamera,
    root,
    faceMeshes,
    setMode,
    getMode: () => mode,
    setUpAxis,
    getUpAxis,
    syncFromCamera,
    hitTestFace,
    setHoverFace,
    getFaceWorldNormal,
    dispose,
  };
}

/* Wire native <button data-gizmo-face="..."> controls inside #gizmo-overlay so
   keyboard and screen-reader users can focus, highlight, and activate every
   cube face without disturbing pointer raycasting on the overlay itself. */
export function bindGizmoFaceControls(overlayEl, { gizmo, onSelectFace, onRender } = {}) {
  if (!overlayEl || typeof overlayEl.querySelectorAll !== "function") {
    return () => {};
  }
  const cleanups = [];
  const buttons = overlayEl.querySelectorAll("button[data-gizmo-face]");
  for (const btn of buttons) {
    const face = btn.dataset ? btn.dataset.gizmoFace : btn.getAttribute("data-gizmo-face");
    if (!CUBE_FACES.includes(face)) continue;

    const handleFocus = () => {
      if (gizmo && gizmo.setHoverFace(face) && onRender) onRender();
    };
    const handleBlur = () => {
      if (gizmo && gizmo.setHoverFace(null) && onRender) onRender();
    };
    const handleClick = (ev) => {
      if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
      if (onSelectFace) onSelectFace(face);
    };

    btn.addEventListener("focus", handleFocus);
    btn.addEventListener("blur", handleBlur);
    btn.addEventListener("click", handleClick);
    cleanups.push(() => {
      btn.removeEventListener("focus", handleFocus);
      btn.removeEventListener("blur", handleBlur);
      btn.removeEventListener("click", handleClick);
    });
  }
  return () => {
    for (const cleanup of cleanups) cleanup();
  };
}

/* Create a color-coded world-origin XYZ axes triad scaled to the loaded
   model's bounding radius and mapped through catiaToWorld(v, mode). */
export function createOriginAxesGroup(radius = 10, mode = "part") {
  const safeMode = normalizeMode(mode);
  const safeRadius = Number.isFinite(radius) && radius > 0 ? radius : 10;
  const axisLength = Math.max(safeRadius * 0.65, 1e-3);
  const headLength = axisLength * 0.16;
  const headRadius = axisLength * 0.045;
  const dotRadius = axisLength * 0.032;

  const group = new THREE.Group();
  group.name = "origin-axes-triad";
  group.userData = {
    mode: safeMode,
    radius: safeRadius,
    axisLength,
    axes: {},
  };

  // Origin center dot.
  const dotGeom = new THREE.SphereGeometry(dotRadius, 12, 10);
  const dotMat = new THREE.MeshBasicMaterial({
    color: 0xf8fafc,
    depthTest: false,
    depthWrite: false,
  });
  const dot = new THREE.Mesh(dotGeom, dotMat);
  dot.name = "origin-dot";
  dot.renderOrder = 6;
  group.add(dot);

  const upRef = new THREE.Vector3(0, 1, 0);

  for (const axis of AXIS_DEFS) {
    const worldDir = catiaToWorld(axis.dir, safeMode).normalize();
    const shaftEnd = worldDir.clone().multiplyScalar(axisLength - headLength * 0.5);
    const tipEnd = worldDir.clone().multiplyScalar(axisLength);
    group.userData.axes[axis.name] = [worldDir.x, worldDir.y, worldDir.z];

    const lineGeom = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(0, 0, 0),
      shaftEnd,
    ]);
    const lineMat = new THREE.LineBasicMaterial({
      color: axis.colorHex,
      depthTest: false,
      depthWrite: false,
    });
    const line = new THREE.Line(lineGeom, lineMat);
    line.name = `origin-axis-${axis.name.toLowerCase()}`;
    line.renderOrder = 5;
    group.add(line);

    const coneGeom = new THREE.ConeGeometry(headRadius, headLength, 12);
    const coneMat = new THREE.MeshBasicMaterial({
      color: axis.colorHex,
      depthTest: false,
      depthWrite: false,
    });
    const cone = new THREE.Mesh(coneGeom, coneMat);
    cone.name = `origin-arrow-${axis.name.toLowerCase()}`;
    cone.position.copy(tipEnd).addScaledVector(worldDir, -headLength * 0.5);
    cone.quaternion.setFromUnitVectors(upRef, worldDir);
    cone.renderOrder = 5;
    group.add(cone);

    const label = makeAxisLabelSprite(axis.name, axis.colorCss, axisLength * 0.22);
    if (label) {
      label.name = `origin-label-${axis.name.toLowerCase()}`;
      label.position.copy(worldDir).multiplyScalar(axisLength + headLength * 0.85);
      label.renderOrder = 7;
      group.add(label);
    }
  }

  return group;
}
