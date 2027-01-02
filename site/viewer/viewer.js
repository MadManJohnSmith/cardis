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
import { createOverlayController } from "./overlay_controller.js";
import init, {
  decode_export,
  decode_inspect,
  decode_part,
  decode_product_structure,
} from "./pkg/port.js";
import { CHECK_EMPTY_MESH, MAX_DEGENERATE_TRIANGLES, qualityBadges, scoreExport } from "./gate.js";
import {
  VIEW_NAMES,
  computeComponents,
  createCadOrbit,
  formatUpAxisKey,
  normalizeUpVector,
  reorderByComponents,
} from "./cadviews.js";
import {
  bindGizmoFaceControls,
  createOrientationGizmo,
  createOriginAxesGroup,
  getGizmoViewportRect,
} from "./orientation_gizmo.js";
import { createReferenceGridGroup } from "./reference_grid.js";
import { ingestFiles } from "./ingest.js";
import {
  buildS42FlatManifest,
  isS42Catalog,
  S42_RENDERED_PART_COUNT,
} from "./submarine.js";
import {
  createFlatAssemblyCatalog,
  loadFlatAssemblyManifest,
} from "./flat_assembly_loader.js";
import {
  SHARED_NEXT_STEPS,
  computeCurrentFit,
  createWasmInitializer,
  dropUnusable,
  parseSharedViewParams,
  resolveNextStep,
} from "./viewer_core.js";
import {
  AssemblyScene,
  firstVisibleHit,
  buildBufferGeometry,
} from "./assembly_scene.js";
import {
  AssemblyUI,
  normalizeFlatAssemblyDocument,
  addedFilesChangedNothing,
} from "./assembly_ui.js";
import {
  enLangAttr,
  isSpanish,
  setEnglishLang,
  t,
} from "./i18n_helper.js";
import {
  DEFAULT_DENSITY_GCM3,
  DEFAULT_MATERIAL_ID,
  DEFAULT_UNIT,
  buildMassPropertiesSnapshot,
  computeMassGrams,
  formatArea,
  formatExtents,
  isUsableBbox,
  formatInvalidVolumeNotice,
  formatMass,
  formatPoint,
  formatVolume,
  getMaterialPreset,
} from "./mass_properties.js";
import {
  CENTER_RETICLE_NDC,
  PARALLEL_TOLERANCE_DEG,
  computeCircleFrom3Points,
  computeDistance,
  computeFaceAngle,
  computeParallelClearance,
  convertLength,
  formatMeasurementBadge,
  formatMeasurementRow,
  formatMeasurementsCsv,
  formatMeasurementsText,
  formatRemoveMeasurementLabel,
  formatReticleStatus,
  formatSizeReadout,
  measurePrompt,
  nextMeasureFocusTarget,
  normalizeUnit,
  nudgeReticleNdc,
  unitAssumptionNote,
  worldFaceNormal,
} from "./measure.js";
import { collectExportScene } from "./export.js";
import { createExportDialog } from "./export_dialog.js";
import {
  SECTION_AXES,
  applyDecodedCut,
  buildClippingPlanes,
  createSectionState,
  displayUnitToOffset,
  encodeSectionCut,
  formatOffset,
  formatSectionValueText,
  offsetToDisplayUnit,
  offsetToSlider,
  resetSectionState,
  resolveAxisOffset,
} from "./section.js";
import {
  applyImportedReview,
  applySectionSnapshot,
  captureSectionSnapshot,
  computeCalloutLayout,
  createCallout,
  createReviewState,
  createSavedView,
  deleteCallout,
  deleteSavedView,
  drawCalloutsToCanvas2D,
  moveSavedView,
  parseReviewJson,
  projectWorldPoint,
  renameSavedView,
  resetReviewState,
  serializeReviewJson,
  toggleCalloutVisibility,
  updateCalloutText,
  updateSavedView,
} from "./review_views.js";
import {
  isFitAllShortcut,
  loadNavigationStyle,
  loadShortcutMode,
  resolveShortcutAction,
  saveNavigationStyle,
  saveShortcutMode,
} from "./shortcuts.js";
import {
  createViewportContextMenu,
  isShortRightClick,
} from "./context_menu.js";
import {
  DEFAULT_DISPLAY_SETTINGS,
  RENDER_MODES,
  SNAPSHOT_PRESETS,
  applyAspectLock,
  clampCreaseAngle,
  clampSnapshotDimensions,
  clampXrayOpacity,
  computePreviewDimensions,
  computeXrayEdgeOpacity,
  formatSnapshotCaption,
  isDefaultDisplaySettings,
  loadDisplaySettings,
  resolveBackgroundColor,
  resolveEffectiveEdgeColor,
  resolveLightingPreset,
  resolveThemeName,
  sanitizeHexColor,
  saveDisplaySettings,
} from "./display_snapshot.js";
import { computeComponentMetrics } from "./geometry_metrics.js";
import { escapeHtml } from "./html_escape.js";
import {
  buildCreaseBuffers,
} from "./crease_geometry.js";
import {
  buildDirectLink,
  buildEmbedSnippet,
  buildEmbedUrl,
  buildViewerHash,
  fetchRemoteModels,
  parseUrlList,
  parseDisplayParams,
  parseViewerHash,
} from "./url_loader.js";
import {
  clampPartIndex,
  createPartBatchState,
  formatPartCounter,
} from "./part_switcher.js";
import {
  addBookmark,
  buildModelFingerprint,
  createViewState,
  deleteBookmark,
  formatBookmarkMeta,
  loadModelBookmarks,
  mergeImportedBookmarks,
  overwriteBookmark,
  parseViewStateJson,
  renameBookmark,
  saveModelBookmarks,
  serializeBookmarkSet,
  serializeSingleView,
  validateViewState,
} from "./view_state.js";

const els = {
  stage: typeof document.querySelector === "function" ? document.querySelector(".stage") : null,
  drop: document.getElementById("drop"),
  dropCompactPrompt: document.getElementById("drop-compact-prompt"),
  input: document.getElementById("file-input"),
  assemblyFolderInput: document.getElementById("assembly-folder-input"),
  s42FolderInput: document.getElementById("s42-folder-input"),
  s42FolderButton: document.getElementById("s42-folder-button"),
  assemblyViewNote: document.getElementById("assembly-view-note"),
  partSwitcher: document.getElementById("part-switcher"),
  partSwitcherSelect: document.getElementById("part-switcher-select"),
  partSwitcherCount: document.getElementById("part-switcher-count"),
  partSwitcherPrev: document.getElementById("part-switcher-prev"),
  partSwitcherNext: document.getElementById("part-switcher-next"),
  status: document.getElementById("status"),
  ingestWarning: document.getElementById("ingest-warning"),
  ingestWarningText: document.getElementById("ingest-warning-text"),
  ingestWarningDismiss: document.getElementById("ingest-warning-dismiss"),
  remoteFetchError: document.getElementById("remote-fetch-error"),
  remoteFetchErrorText: document.getElementById("remote-fetch-error-text"),
  remoteFetchErrorEdit: document.getElementById("remote-fetch-error-edit"),
  remoteFetchErrorDismiss: document.getElementById("remote-fetch-error-dismiss"),
  sceneWrap: document.getElementById("scene-wrap"),
  canvas: document.getElementById("scene"),
  stageDropOverlay: document.getElementById("stage-drop-overlay"),
  stageDropTitle: document.getElementById("stage-drop-title"),
  stageDropSub: document.getElementById("stage-drop-sub"),
  sceneLoader: document.getElementById("scene-loader"),
  sceneLoaderTitle: document.getElementById("scene-loader-title"),
  sceneLoaderBar: document.getElementById("scene-loader-bar"),
  sceneLoaderFill: document.getElementById("scene-loader-fill"),
  sceneLoaderCount: document.getElementById("scene-loader-count"),
  sceneLoaderPct: document.getElementById("scene-loader-pct"),
  gizmoOverlay: document.getElementById("gizmo-overlay"),
  errorPanel: document.getElementById("error-panel"),
  errorClass: document.getElementById("error-class"),
  errorDetail: document.getElementById("error-detail"),
  errorReportLink: document.getElementById("error-report-link"),
  errorAddMissing: document.getElementById("error-add-missing"),
  errorTryAnother: document.getElementById("error-try-another"),
  errorLoadSample: document.getElementById("error-load-sample"),
  gate: document.getElementById("gate"),
  gatePanel: document.getElementById("gate-panel"),
  massPanel: document.getElementById("mass-panel"),
  massUnitToggle: document.getElementById("mass-unit-toggle"),
  massMaterial: document.getElementById("mass-material"),
  massDensity: document.getElementById("mass-density"),
  massExtents: document.getElementById("mass-extents"),
  massArea: document.getElementById("mass-area"),
  massVolume: document.getElementById("mass-volume"),
  massCog: document.getElementById("mass-cog"),
  massWeight: document.getElementById("mass-weight"),
  massNotice: document.getElementById("mass-notice"),
  cogToggle: document.getElementById("cog-toggle"),
  massCopyJson: document.getElementById("mass-copy-json"),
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
  xrayBtn: document.getElementById("xray-toggle"),
  hlrBtn: document.getElementById("hlr-toggle"),
  edgesBtn: document.getElementById("edges-toggle"),
  shadingBtn: document.getElementById("shading-toggle"),
  materialBtn: document.getElementById("material-toggle"),
  axesBtn: document.getElementById("axes-toggle"),
  gridBtn: document.getElementById("grid-toggle"),
  bboxBtn: document.getElementById("bbox-toggle"),
  exportBtn: document.getElementById("export-open"),
  exportModal: document.getElementById("export-modal"),
  savePngBtn: document.getElementById("save-png"),
  measureBtn: document.getElementById("measure-toggle"),
  measureTools: document.getElementById("measure-tools"),
  shareBtn: document.getElementById("share-view"),
  saveViewBtn: document.getElementById("save-view-btn"),
  searchInput: document.getElementById("assembly-search"),
  searchClearBtn: document.getElementById("assembly-search-clear"),
  searchCount: document.getElementById("assembly-search-count"),
  assemblyHiddenSelectionBanner: document.getElementById("assembly-hidden-selection-banner"),
  sizeReadout: document.getElementById("size-readout"),
  bboxReadout: document.getElementById("bbox-readout"),
  viewButtons: {
    iso: document.getElementById("view-iso"),
    front: document.getElementById("view-front"),
    back: document.getElementById("view-back"),
    top: document.getElementById("view-top"),
    bottom: document.getElementById("view-bottom"),
    left: document.getElementById("view-left"),
    right: document.getElementById("view-right"),
  },
  projectionBtn: document.getElementById("projection-toggle"),
  upZBtn: document.getElementById("up-z"),
  upYBtn: document.getElementById("up-y"),
  upFlipBtn: document.getElementById("up-flip"),
  orbitModeBtn: document.getElementById("orbit-mode-toggle"),
  curveState: document.getElementById("curve-state"),
  assemblyPanel: document.getElementById("assembly-panel"),
  inspectorPanel: document.getElementById("inspector-panel"),
  assemblyTreeContainer: document.getElementById("assembly-tree-container"),
  assemblySummaryBar: document.getElementById("assembly-summary-bar"),
  assemblyMassRollup: document.getElementById("assembly-mass-rollup"),
  assemblyMissingBanner: document.getElementById("assembly-missing-banner"),
  assemblyActions: document.getElementById("assembly-actions"),
  assemblySwitcherContainer: document.getElementById("assembly-switcher-container"),
  instanceInspector: document.getElementById("instance-inspector"),
  explodedToolbar: document.getElementById("exploded-view-toolbar"),
  sectionBtn: document.getElementById("section-toggle"),
  sectionPanel: document.getElementById("section-panel"),
  reviewBtn: document.getElementById("review-toggle"),
  reviewPanel: document.getElementById("review-panel"),
  calloutOverlay: document.getElementById("callout-overlay"),
  calloutLines: document.getElementById("callout-lines"),
  calloutPins: document.getElementById("callout-pins"),
  shareMsg: document.getElementById("share-msg"),
};

/* ---- three.js scaffolding (created once) ---- */

// A browser with WebGL turned off (or a headless one without a GPU) cannot
// draw: say so on the page instead of staying at "loading the decoder…".
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas: els.canvas, antialias: true, alpha: true });
} catch (err) {
  els.status.textContent = "This browser cannot draw 3D: WebGL is turned off or not available.";
  els.errorPanel.hidden = false;
  els.errorClass.textContent = "webgl-unavailable";
  const errMsg = String(err && err.message ? err.message : err);
  setEnglishLang(els.errorDetail, errMsg);
  els.errorDetail.textContent = errMsg;
  const next = document.getElementById("error-next");
  if (next) next.textContent = "Turn on hardware acceleration in the browser's settings, or open this page in another browser.";
  throw err;
}
function safeLocalStorage() {
  try {
    return typeof localStorage !== "undefined" ? localStorage : null;
  } catch {
    return null;
  }
}
function getActiveThemeName() {
  const attr =
    document.documentElement && typeof document.documentElement.getAttribute === "function"
      ? document.documentElement.getAttribute("data-theme")
      : null;
  const prefersLight =
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    !!window.matchMedia("(prefers-color-scheme: light)").matches;
  return resolveThemeName(attr, prefersLight);
}
let displaySettings = loadDisplaySettings(safeLocalStorage());
let resolvedBackground = resolveBackgroundColor(
  displaySettings.backgroundPreset,
  displaySettings.customBackground,
  getActiveThemeName(),
);
renderer.setClearColor(resolvedBackground, 1);
const scene = new THREE.Scene();
const perspCamera = new THREE.PerspectiveCamera(50, 1, 0.01, 1e7);
const orthoCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, -100, 100);
let camera = perspCamera;
let projectionMode = "perspective";
const initialLighting = resolveLightingPreset(displaySettings.lightingPreset);
const hemiLight = new THREE.HemisphereLight(0xcfe6ff, 0x202a3c, initialLighting.hemiIntensity);
scene.add(hemiLight);
// The key light rides the active camera (CATIA's view-relative lamp): the
// visible side stays lit and orbiting never turns a face black. Both
// cameras join the scene so the light's target updates its matrices.
scene.add(perspCamera);
scene.add(orthoCamera);
const key = new THREE.DirectionalLight(0xffffff, initialLighting.keyIntensity);
key.position.set(1, 2, 1.5);
camera.add(key);
camera.add(key.target);
const ORBIT_MODE_STORAGE_KEY = "cardis-viewer-orbit-mode";
const UP_AXIS_STORAGE_KEY = "cardis-viewer-up-axis";

function loadOrbitModePref() {
  try {
    const storage = safeLocalStorage();
    if (!storage || typeof storage.getItem !== "function") return "fixed";
    return storage.getItem(ORBIT_MODE_STORAGE_KEY) === "free" ? "free" : "fixed";
  } catch {
    return "fixed";
  }
}

function saveOrbitModePref(mode) {
  const normalized = mode === "free" ? "free" : "fixed";
  try {
    const storage = safeLocalStorage();
    if (storage && typeof storage.setItem === "function") {
      storage.setItem(ORBIT_MODE_STORAGE_KEY, normalized);
    }
  } catch {
    /* storage unavailable */
  }
}

function loadUpAxisPref() {
  try {
    const storage = safeLocalStorage();
    if (!storage || typeof storage.getItem !== "function") return null;
    const raw = storage.getItem(UP_AXIS_STORAGE_KEY);
    return normalizeUpVector(raw);
  } catch {
    return null;
  }
}

function saveUpAxisPref(upAxis) {
  const key = formatUpAxisKey(upAxis);
  try {
    const storage = safeLocalStorage();
    if (!storage) return;
    if (key && typeof storage.setItem === "function") {
      storage.setItem(UP_AXIS_STORAGE_KEY, key);
    } else if (!key && typeof storage.removeItem === "function") {
      storage.removeItem(UP_AXIS_STORAGE_KEY);
    }
  } catch {
    /* storage unavailable */
  }
}

const savedOrbitMode = loadOrbitModePref();
const savedUpAxis = loadUpAxisPref();
const orientationGizmo = createOrientationGizmo({ mode: "part", upAxis: savedUpAxis });
let showOriginAxes = false;
let originAxesGroup = null;
let showReferenceGrid = Boolean(displaySettings.showGrid);
let referenceGridGroup = null;
const bboxOverlayScene = new THREE.Scene();
let showBoundingBox = false;
let bboxOverlayGroup = null;
const renderSize = new THREE.Vector2();

function disposeObjectTree(obj) {
  if (!obj) return;
  obj.traverse((child) => {
    if (child.geometry) child.geometry.dispose();
    if (child.material) {
      const mats = Array.isArray(child.material) ? child.material : [child.material];
      for (const m of mats) {
        if (m.map) m.map.dispose();
        m.dispose();
      }
    }
  });
}

function refreshOriginAxes(radiusOverride = null) {
  const mode = orientationGizmo.getMode();
  const radius =
    Number.isFinite(radiusOverride) && radiusOverride > 0
      ? radiusOverride
      : (sceneBounds && sceneBounds.radius) || 10;
  if (originAxesGroup) {
    scene.remove(originAxesGroup);
    disposeObjectTree(originAxesGroup);
  }
  originAxesGroup = createOriginAxesGroup(radius, mode);
  originAxesGroup.visible = showOriginAxes;
  scene.add(originAxesGroup);
}
refreshOriginAxes(10);

function refreshReferenceGrid(radiusOverride = null) {
  const mode = orientationGizmo.getMode();
  const radius =
    Number.isFinite(radiusOverride) && radiusOverride > 0
      ? radiusOverride
      : (sceneBounds && sceneBounds.radius) || 10;
  if (referenceGridGroup) {
    scene.remove(referenceGridGroup);
    disposeObjectTree(referenceGridGroup);
  }
  referenceGridGroup = createReferenceGridGroup(radius, mode, resolvedBackground);
  // The helper's normal is +Y; follow the active up axis (part, assembly or override).
  referenceGridGroup.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), orientationGizmo.getUpAxis());
  referenceGridGroup.visible = showReferenceGrid;
  scene.add(referenceGridGroup);
}
refreshReferenceGrid(10);

function disposeBoundingBoxOverlay() {
  if (!bboxOverlayGroup) return;
  bboxOverlayScene.remove(bboxOverlayGroup);
  disposeObjectTree(bboxOverlayGroup);
  bboxOverlayGroup = null;
}

function clearBoundingBoxReadout() {
  if (!els.bboxReadout) return;
  els.bboxReadout.textContent = "";
  els.bboxReadout.hidden = true;
}

function formatBoundingBoxReadout(size, unit = "mm", instanceLabel = null) {
  const u = normalizeUnit(unit);
  const fmt = (v) => Number(convertLength(v, u).toPrecision(4));
  const dims = `${fmt(size.x)} × ${fmt(size.y)} × ${fmt(size.z)}`;
  return instanceLabel
    ? `Bounding box (${instanceLabel}): ${dims} ${u}`
    : `Bounding box: ${dims} ${u}`;
}

function syncBoundingBoxOverlay() {
  disposeBoundingBoxOverlay();
  if (els.bboxBtn) {
    els.bboxBtn.setAttribute("aria-pressed", showBoundingBox ? "true" : "false");
  }
  if (!showBoundingBox) {
    clearBoundingBoxReadout();
    requestRender();
    return;
  }

  let box = null;
  let worldMatrix = null;
  let instanceLabel = null;

  if (viewerState.mode === "assembly") {
    const selectedId = assemblyUI ? assemblyUI.selectedInstanceId : null;
    if (selectedId) {
      box = assemblyScene.computeInstanceBoundingBox(selectedId, "catia");
      instanceLabel = selectedId;
    } else {
      box = assemblyScene.computeBoundingBox("catia");
    }
    worldMatrix = assemblyScene.root.matrix;
  } else {
    const target = meshObject || displayGroup;
    if (target) {
      box = new THREE.Box3().setFromObject(target);
    }
  }

  if (!box || box.isEmpty()) {
    clearBoundingBoxReadout();
    requestRender();
    return;
  }

  const size = box.getSize(new THREE.Vector3());
  if (
    !Number.isFinite(size.x) ||
    !Number.isFinite(size.y) ||
    !Number.isFinite(size.z) ||
    size.x <= 0 ||
    size.y <= 0 ||
    size.z <= 0
  ) {
    clearBoundingBoxReadout();
    requestRender();
    return;
  }

  const center = box.getCenter(new THREE.Vector3());
  const boxGeom = new THREE.BoxGeometry(size.x, size.y, size.z);
  const edgesGeom = new THREE.EdgesGeometry(boxGeom);
  boxGeom.dispose();

  const wireMat = new THREE.LineBasicMaterial({
    color: 0x0ea5e9,
    transparent: true,
    opacity: 0.9,
    depthWrite: false,
  });
  const wireframe = new THREE.LineSegments(edgesGeom, wireMat);
  wireframe.name = "bounding-box-wireframe";
  wireframe.position.copy(center);

  const group = new THREE.Group();
  group.name = "bounding-box-overlay";
  group.add(wireframe);
  if (worldMatrix) {
    group.matrixAutoUpdate = false;
    group.matrix.copy(worldMatrix);
    group.matrixWorldNeedsUpdate = true;
  }
  bboxOverlayGroup = group;
  bboxOverlayScene.add(bboxOverlayGroup);

  if (els.bboxReadout) {
    els.bboxReadout.textContent = formatBoundingBoxReadout(size, displayUnit, instanceLabel);
    els.bboxReadout.hidden = false;
  }
  requestRender();
}

function renderBoundingBoxOverlay(w, h) {
  if (!bboxOverlayGroup || !showBoundingBox || w <= 0 || h <= 0) return;
  const savedClipping = renderer.clippingPlanes;
  const savedAutoClear = renderer.autoClear;
  renderer.clippingPlanes = [];
  renderer.autoClear = false;
  renderer.setScissorTest(false);
  renderer.setViewport(0, 0, w, h);
  renderer.render(bboxOverlayScene, camera);
  renderer.autoClear = savedAutoClear;
  renderer.clippingPlanes = savedClipping;
}

function renderFrame() {
  if (contextLost) return;
  if (els.gizmoOverlay) els.gizmoOverlay.hidden = els.canvas.hidden;
  if (els.canvas.hidden) {
    if (els.calloutOverlay) els.calloutOverlay.hidden = true;
    return;
  }

  renderer.getSize(renderSize);
  const w = renderSize.x;
  const h = renderSize.y;
  renderer.setScissorTest(false);
  renderer.setViewport(0, 0, w, h);
  updateMeasureLabelScales(camera, h);
  renderer.render(scene, camera);
  renderBoundingBoxOverlay(w, h);

  if (orientationGizmo && w > 0 && h > 0) {
    const savedClipping = renderer.clippingPlanes;
    const savedAutoClear = renderer.autoClear;
    const rect = getGizmoViewportRect(w, h);
    if (rect.width > 0 && rect.height > 0) {
      renderer.clippingPlanes = [];
      renderer.autoClear = false;
      renderer.setScissorTest(true);
      renderer.setViewport(rect.x, rect.y, rect.width, rect.height);
      renderer.setScissor(rect.x, rect.y, rect.width, rect.height);
      renderer.clearDepth();
      orientationGizmo.syncFromCamera(camera);
      renderer.render(orientationGizmo.scene, orientationGizmo.camera);
      renderer.setScissorTest(false);
      renderer.setViewport(0, 0, w, h);
      renderer.autoClear = savedAutoClear;
      renderer.clippingPlanes = savedClipping;
    }
  }
  if (typeof syncCalloutOverlay === "function") {
    syncCalloutOverlay();
  }
}

/* Coalesced on-demand render scheduler: at most one rAF pending at a time. */
let renderRafId = 0;
let contextLost = false;
let isCapturingSnapshot = false;
function requestRender() {
  if (contextLost || renderRafId || isCapturingSnapshot) return;
  renderRafId = requestAnimationFrame(() => {
    renderRafId = 0;
    if (contextLost || isCapturingSnapshot) return;
    renderFrame();
  });
}
function cancelPendingRender() {
  if (renderRafId) {
    cancelAnimationFrame(renderRafId);
    renderRafId = 0;
  }
}

// The pose-based orbit controller (site/viewer/cadviews.js): drag orbit,
// screen-space pan, wheel/pinch dolly, keyboard orbit/zoom, ortho sync,
// CAD mouse navigation presets, and the 7 CAD-view presets.
let navigationStyle = loadNavigationStyle();
const orbit = createCadOrbit(camera, els.canvas, {
  orbitMode: savedOrbitMode,
  upAxis: savedUpAxis,
  navigationStyle,
  shouldHandleKey: (ev) =>
    !(
      measuring &&
      reticleAimMode &&
      (ev.key === "ArrowLeft" ||
        ev.key === "ArrowRight" ||
        ev.key === "ArrowUp" ||
        ev.key === "ArrowDown")
    ),
  onChange: () => {
    if (measuring && document.activeElement === els.canvas) {
      syncMeasureReticle({ focusTarget: els.canvas });
    } else if (measuring && isKeyboardReticleVisible()) {
      syncMeasureReticle();
    }
    requestRender();
    publishState();
  },
});

function syncOrientationControls() {
  const ro = orbit.readout();
  const [ux, uy, uz] = ro.upAxis || [0, 0, 1];
  const isZUp = Math.abs(uz) >= Math.abs(uy) && Math.abs(uz) >= Math.abs(ux);
  const isYUp = Math.abs(uy) > Math.abs(uz) && Math.abs(uy) >= Math.abs(ux);
  const isFlipped = isZUp ? uz < 0 : isYUp ? uy < 0 : ux < 0;
  if (els.upZBtn) els.upZBtn.setAttribute("aria-pressed", String(isZUp));
  if (els.upYBtn) els.upYBtn.setAttribute("aria-pressed", String(isYUp));
  if (els.upFlipBtn) els.upFlipBtn.setAttribute("aria-pressed", String(isFlipped));
  if (els.orbitModeBtn) {
    els.orbitModeBtn.setAttribute("aria-pressed", String(ro.orbitMode === "free"));
  }
}
syncOrientationControls();

function setProjection(mode) {
  const nextMode = mode === "orthographic" ? "orthographic" : "perspective";
  if (nextMode === projectionMode) return;
  const nextCamera = nextMode === "orthographic" ? orthoCamera : perspCamera;
  nextCamera.add(key);
  nextCamera.add(key.target);
  camera = nextCamera;
  projectionMode = nextMode;
  const rect = els.canvas.getBoundingClientRect();
  const aspect = Math.max(rect.width, 1) / Math.max(rect.height, 1);
  if (camera.isPerspectiveCamera) {
    camera.aspect = aspect;
    camera.updateProjectionMatrix();
  }
  orbit.setCamera(camera, { aspect, fov: perspCamera.fov });
  if (els.projectionBtn) {
    els.projectionBtn.setAttribute("aria-pressed", String(projectionMode === "orthographic"));
  }
  requestRender();
  publishState();
}

let meshObject = null;
let curveGroup = null;
let displayGroup = null;
let solidMaterial = null;
const hlrMaterial = new THREE.MeshBasicMaterial({
  color: resolvedBackground,
  side: THREE.DoubleSide,
  polygonOffset: true,
  polygonOffsetFactor: 1,
  polygonOffsetUnits: 1,
});
let showCurves = false;
let showWireframe = false;
let showHiddenLine = displaySettings.renderMode === RENDER_MODES.hlr;
if (showHiddenLine) displaySettings = { ...displaySettings, xrayEnabled: false };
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
let bodiesDom = null; // cached DOM nodes patched in place per decoded part
let bodiesEpoch = 0; // guards the async body labeling across reloads
let bodySelectionMaterial = null; // non-mutating terracotta highlight material in Part Mode
let selectedBodyIndex = null; // currently selected Part Mode body index (0..N-1) or null
let isolatedBodyIndex = null; // currently isolated Part Mode body index (0..N-1) or null
let viewportContextMenu = null; // custom right-click context menu anchored in #scene-wrap
let loadEpoch = 0; // monotonic counter guarding overlapping async model loads
let shareMsgTimer = null; // auto-dismiss timer for transient #share-msg notices
let sceneBounds = null; // { center, radius } — the loaded model's fit bounds
let cogMarkerGroup = null; // 3D Center of Gravity crosshair pin in Part mode
let showCogMarker = false;
let displayUnit = DEFAULT_UNIT;
let massMaterialId = DEFAULT_MATERIAL_ID;
let massDensityGcm3 = DEFAULT_DENSITY_GCM3;
let massDensityValid = true;
let currentMassSummary = null; // latest decoded Part summary for live unit/material updates

function nextLoadEpoch() {
  loadEpoch += 1;
  return loadEpoch;
}

function isStaleLoad(epoch) {
  return epoch !== loadEpoch;
}

/* ---- Assembly Subsystems (Phase 6) ---- */

const assemblyScene = new AssemblyScene(scene, {
  defaultMaterial: null,
  applyRootBasis: true,
  edgeThresholdAngle: displaySettings.creaseAngleDeg,
  xrayEnabled: displaySettings.xrayEnabled,
  xrayOpacity: displaySettings.xrayOpacity / 100,
  onEdgesUpdated: requestRender,
});
assemblyScene.setHlrBackgroundColor(resolvedBackground);
assemblyScene.setEdgeColor(
  resolveEffectiveEdgeColor(displaySettings.edgeColor, resolvedBackground, displaySettings.renderMode),
);
if (showHiddenLine) {
  assemblyScene.setHiddenLineRemoved(true);
}

let activeCatalog = null;
let activePartBatch = null;
let renderedPartBatch = null;

function syncPartSwitcherUI() {
  if (!els.partSwitcher) return;
  if (!activePartBatch || activePartBatch.entries.length < 2) {
    els.partSwitcher.hidden = true;
    if (els.partSwitcherSelect && renderedPartBatch !== null) {
      if (typeof els.partSwitcherSelect.replaceChildren === "function") {
        els.partSwitcherSelect.replaceChildren();
      } else {
        els.partSwitcherSelect.innerHTML = "";
      }
      renderedPartBatch = null;
    }
    if (els.partSwitcherCount) els.partSwitcherCount.textContent = "1 / 1";
    if (els.partSwitcherPrev) els.partSwitcherPrev.disabled = true;
    if (els.partSwitcherNext) els.partSwitcherNext.disabled = true;
    return;
  }

  const total = activePartBatch.entries.length;
  const idx = clampPartIndex(activePartBatch.index, total);
  activePartBatch.index = idx;

  if (els.partSwitcherSelect && renderedPartBatch !== activePartBatch) {
    const options = activePartBatch.entries.map((entry, i) => {
      const opt = document.createElement("option");
      opt.value = String(i);
      opt.textContent = activePartBatch.labels[i] || entry.name || `part-${i + 1}.CATPart`;
      if (entry && entry.path) opt.title = entry.path;
      return opt;
    });
    if (typeof els.partSwitcherSelect.replaceChildren === "function") {
      els.partSwitcherSelect.replaceChildren(...options);
    } else {
      els.partSwitcherSelect.innerHTML = "";
      for (const opt of options) els.partSwitcherSelect.appendChild(opt);
    }
    renderedPartBatch = activePartBatch;
  }

  if (els.partSwitcherSelect) els.partSwitcherSelect.value = String(idx);
  if (els.partSwitcherCount) els.partSwitcherCount.textContent = formatPartCounter(idx, total);
  if (els.partSwitcherPrev) els.partSwitcherPrev.disabled = idx <= 0;
  if (els.partSwitcherNext) els.partSwitcherNext.disabled = idx >= total - 1;
  els.partSwitcher.hidden = false;
}

function clearPartBatch() {
  activePartBatch = null;
  syncPartSwitcherUI();
}

function setPartBatch(catalog, entries, initialIndex = 0) {
  activePartBatch = createPartBatchState(catalog, entries, initialIndex);
  if (activePartBatch) {
    activeCatalog = catalog;
  }
  syncPartSwitcherUI();
}

async function loadPartBatchEntry(index, epoch = nextLoadEpoch()) {
  if (!activePartBatch || activePartBatch.entries.length < 2) return;
  const batch = activePartBatch;
  const targetIndex = clampPartIndex(index, batch.entries.length);
  batch.index = targetIndex;
  syncPartSwitcherUI();

  const entry = batch.entries[targetIndex];
  let bytes;
  try {
    bytes = await entry.getBytes();
  } catch (err) {
    if (isStaleLoad(epoch)) return;
    resetBeforeDecode("part", entry.name, { preservePartBatch: true });
    els.canvas.hidden = true;
    const errorClass = (err && err.error_class) || "ingest-error";
    const detail = (err && err.detail) || (err && err.message) || String(err);
    viewerState.status = "failed";
    viewerState.error = { error_class: errorClass, detail };
    showError(errorClass, detail);
    setStatus(`${entry.name}: decode failed`);
    publishState();
    return;
  }
  if (isStaleLoad(epoch)) return;
  const partFile = new File([bytes], entry.name);
  await loadFile(partFile, epoch, { preservePartBatch: true });
}

if (els.partSwitcherSelect) {
  els.partSwitcherSelect.addEventListener("change", () => {
    if (!activePartBatch) return;
    loadPartBatchEntry(Number(els.partSwitcherSelect.value));
  });
}
if (els.partSwitcherPrev) {
  els.partSwitcherPrev.addEventListener("click", () => {
    if (!activePartBatch || activePartBatch.index <= 0) return;
    loadPartBatchEntry(activePartBatch.index - 1);
  });
}
if (els.partSwitcherNext) {
  els.partSwitcherNext.addEventListener("click", () => {
    if (!activePartBatch || activePartBatch.index >= activePartBatch.entries.length - 1) return;
    loadPartBatchEntry(activePartBatch.index + 1);
  });
}

const assemblyUI = new AssemblyUI({
  document: window.document,
  treeContainer: els.assemblyTreeContainer,
  summaryContainer: els.assemblySummaryBar,
  massRollupContainer: els.assemblyMassRollup,
  missingBannerContainer: els.assemblyMissingBanner,
  hiddenSelectionBanner: els.assemblyHiddenSelectionBanner,
  searchInput: els.searchInput,
  searchClearBtn: els.searchClearBtn,
  searchCountEl: els.searchCount,
  actionsContainer: els.assemblyActions,
  inspectorContainer: els.instanceInspector,
  switcherContainer: els.assemblySwitcherContainer,
  toolbarContainer: els.explodedToolbar,
  scene: assemblyScene,
  onAddMissingFiles: () => {
    if (els.input) els.input.click();
  },
  onSelectMissingFolder: () => {
    if (els.assemblyFolderInput) {
      els.assemblyFolderInput.click();
    } else if (els.s42FolderInput) {
      els.s42FolderInput.click();
    }
  },
  onExplodeChange: () => {
    syncBoundingBoxOverlay();
    requestRender();
  },
  onSelectInstance: (rec, _el, opts) => {
    if (rec && rec.instance_name && (!opts || opts.frame !== false)) {
      assemblyScene.frameInstance(rec.instance_name, orbit);
    }
    requestRender();
    publishState();
    syncBoundingBoxOverlay();
  },
  onToggleVisibility: () => {
    syncBoundingBoxOverlay();
    requestRender();
  },
  onIsolateInstance: (instanceId, isIsolated) => {
    if (isIsolated && instanceId) {
      assemblyScene.frameInstance(instanceId, orbit);
    }
    syncBoundingBoxOverlay();
    requestRender();
    publishState();
  },
  onShowAll: () => {
    syncBoundingBoxOverlay();
    requestRender();
  },
  onGhostChange: () => {
    requestRender();
  },
  onUnitChange: (nextUnit) => {
    setDisplayUnit(nextUnit);
  },

  onSwitchProduct: async (cand) => {
    if (!activeCatalog || !cand) return;
    const catalog = activeCatalog;
    const epoch = nextLoadEpoch();
    try {
      await loadAssemblyFromCatalog(catalog, cand.name, epoch);
    } catch (err) {
      if (isStaleLoad(epoch)) return;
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
  const aspect = w / h;
  renderer.setSize(w, h, false);
  renderer.setPixelRatio(window.devicePixelRatio);
  perspCamera.aspect = aspect;
  perspCamera.updateProjectionMatrix();
  orbit.setAspect(aspect);
  if (els.gizmoOverlay) {
    const gRect = getGizmoViewportRect(w, h);
    els.gizmoOverlay.style.left = `${gRect.x}px`;
    els.gizmoOverlay.style.bottom = `${gRect.y}px`;
    els.gizmoOverlay.style.width = `${gRect.width}px`;
    els.gizmoOverlay.style.height = `${gRect.height}px`;
  }
  orbit.update();
  requestRender();
}
window.addEventListener("resize", resize);

els.canvas.addEventListener("webglcontextlost", (ev) => {
  ev.preventDefault();
  contextLost = true;
  cancelPendingRender();
  showError(
    "webgl-context-lost",
    "The browser's 3D graphics context was lost (GPU reset or memory pressure). Rendering is paused while waiting for recovery.",
  );
  setStatus("3D graphics context lost — waiting to recover…");
});

els.canvas.addEventListener("webglcontextrestored", () => {
  contextLost = false;
  clearError();
  resize();
  setStatus(
    viewerState.fileName
      ? `${viewerState.fileName} — 3D graphics context restored.`
      : "3D graphics context restored.",
  );
});
function setUIMode(mode) {
  orbit.setMode(mode);
  orientationGizmo.setMode(mode);
  syncOrientationControls();
  if (mode === "assembly") {
    if (els.assemblyPanel) els.assemblyPanel.hidden = false;
    if (els.inspectorPanel) els.inspectorPanel.hidden = false;
    if (els.explodedToolbar) els.explodedToolbar.hidden = false;
    if (els.massPanel) els.massPanel.hidden = true;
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
  refreshOriginAxes();
  refreshReferenceGrid();
  requestRender();
}

function disposeCogMarker() {
  if (!cogMarkerGroup) return;
  scene.remove(cogMarkerGroup);
  cogMarkerGroup.traverse((child) => {
    if (child.geometry) child.geometry.dispose();
    if (child.material) child.material.dispose();
  });
  cogMarkerGroup = null;
}

function syncCogMarker(centroid) {
  disposeCogMarker();
  if (!showCogMarker || !Array.isArray(centroid) || centroid.length < 3) {
    requestRender();
    return;
  }
  const radius = sceneBounds ? Math.max(sceneBounds.radius, 1e-3) : 10;
  const arm = radius * 0.14;
  const dotRadius = radius * 0.025;
  const group = new THREE.Group();
  group.name = "cog-marker";
  group.position.set(centroid[0], centroid[1], centroid[2]);

  const linePositions = new Float32Array([
    -arm, 0, 0, arm, 0, 0,
    0, -arm, 0, 0, arm, 0,
    0, 0, -arm, 0, 0, arm,
  ]);
  const lineGeom = new THREE.BufferGeometry();
  lineGeom.setAttribute("position", new THREE.BufferAttribute(linePositions, 3));
  const lineMat = new THREE.LineBasicMaterial({
    color: 0xf06d3d,
    depthTest: false,
    transparent: true,
    opacity: 0.95,
  });
  const cross = new THREE.LineSegments(lineGeom, lineMat);
  cross.renderOrder = 999;
  group.add(cross);

  const pinGeom = new THREE.SphereGeometry(dotRadius, 16, 12);
  const pinMat = new THREE.MeshBasicMaterial({
    color: 0xf06d3d,
    depthTest: false,
  });
  const pin = new THREE.Mesh(pinGeom, pinMat);
  pin.renderOrder = 1000;
  group.add(pin);

  cogMarkerGroup = group;
  scene.add(cogMarkerGroup);
  requestRender();
}

function setMassDensityInvalid(invalid) {
  massDensityValid = !invalid;
  if (els.massDensity) {
    els.massDensity.setAttribute("aria-invalid", invalid ? "true" : "false");
    const wrap = els.massDensity.closest(".mass-density-wrap");
    if (wrap) wrap.classList.toggle("is-invalid", invalid);
  }
}

let lastAnnouncedMassNotice = "";
const sceneLoaderAnnounceState = {
  active: false,
  lastMilestone: -1,
  total: 0,
  title: "",
};

function translateViewerText(text) {
  const raw = text == null ? "" : String(text).trim();
  if (!raw) return "";
  if (
    typeof document !== "undefined" &&
    document.documentElement &&
    isSpanish() &&
    typeof window !== "undefined" &&
    window.CARDIS &&
    typeof window.CARDIS.translateViewerText === "function"
  ) {
    return window.CARDIS.translateViewerText(raw);
  }
  return raw;
}

function announceViewerStatus(message, options) {
  if (
    typeof window !== "undefined" &&
    window.CARDIS &&
    typeof window.CARDIS.announceStatus === "function"
  ) {
    const text = translateViewerText(message);
    if (!text) return;
    window.CARDIS.announceStatus(text, options);
  }
}

function clearMassProperties() {
  currentMassSummary = null;
  lastAnnouncedMassNotice = "";
  disposeCogMarker();
  if (els.massPanel) els.massPanel.hidden = true;
  if (els.massExtents) els.massExtents.textContent = "—";
  if (els.massArea) els.massArea.textContent = "—";
  if (els.massVolume) els.massVolume.textContent = "—";
  if (els.massCog) els.massCog.textContent = "—";
  if (els.massWeight) els.massWeight.textContent = "—";
  if (els.massNotice) {
    els.massNotice.hidden = true;
    els.massNotice.classList.toggle("is-error", false);
    els.massNotice.textContent = "";
  }
  if (els.cogToggle) {
    els.cogToggle.disabled = true;
    els.cogToggle.setAttribute("aria-pressed", "false");
  }
  viewerState.massProperties = null;
}

function renderMassProperties(summary) {
  currentMassSummary = summary || null;
  if (!summary || !summary.mass_properties || viewerState.mode !== "part") {
    clearMassProperties();
    return;
  }
  const mp = summary.mass_properties;
  const bbox = summary.bounding_box || null;
  const valid = Boolean(mp.volume_valid && typeof mp.volume === "number");
  const densityValid =
    massDensityValid &&
    typeof massDensityGcm3 === "number" &&
    Number.isFinite(massDensityGcm3) &&
    massDensityGcm3 > 0;

  if (els.massPanel) els.massPanel.hidden = false;
  if (els.massExtents) els.massExtents.textContent = formatExtents(bbox, displayUnit);
  if (els.massArea) els.massArea.textContent = formatArea(mp.surface_area, displayUnit);

  const massGrams = valid && densityValid ? computeMassGrams(mp.volume, massDensityGcm3) : null;
  if (els.massVolume) els.massVolume.textContent = valid ? formatVolume(mp.volume, displayUnit) : "—";
  if (els.massCog) els.massCog.textContent = valid ? formatPoint(mp.centroid, displayUnit) : "—";
  if (els.massWeight) els.massWeight.textContent = valid && densityValid ? formatMass(massGrams) : "—";

  if (els.massNotice) {
    if (!valid) {
      const notice = formatInvalidVolumeNotice(mp.volume_invalid_reason);
      els.massNotice.textContent = notice;
      els.massNotice.classList.toggle("is-error", false);
      els.massNotice.hidden = false;
      if (notice && notice !== lastAnnouncedMassNotice) {
        lastAnnouncedMassNotice = notice;
        announceViewerStatus(notice);
      }
    } else if (!densityValid) {
      els.massNotice.textContent = t("mass.invalidDensity");
      els.massNotice.classList.toggle("is-error", true);
      els.massNotice.hidden = false;
      if (lastAnnouncedMassNotice !== els.massNotice.textContent) {
        lastAnnouncedMassNotice = els.massNotice.textContent;
        announceViewerStatus(lastAnnouncedMassNotice);
      }
    } else {
      els.massNotice.hidden = true;
      els.massNotice.classList.toggle("is-error", false);
      els.massNotice.textContent = "";
      lastAnnouncedMassNotice = "";
    }
  }

  if (els.cogToggle) {
    els.cogToggle.disabled = !valid;
    if (!valid) {
      showCogMarker = false;
    }
    els.cogToggle.setAttribute("aria-pressed", showCogMarker && valid ? "true" : "false");
  }

  syncCogMarker(valid ? mp.centroid : null);

  viewerState.massProperties = {
    unit: displayUnit,
    materialId: massMaterialId,
    densityGcm3: densityValid ? massDensityGcm3 : null,
    cogMarkerVisible: showCogMarker && valid,
    massGrams,
    raw: mp,
  };
}

let restoreCanvasFocusAfterLoader = false;

function showSceneLoader(completed, total, title) {
  if (!els.sceneLoader) return;
  const wasHidden = els.sceneLoader.hidden;
  const safeTotal = Math.max(Number(total) || 0, 0);
  const safeDone = Math.max(0, Math.min(Number(completed) || 0, safeTotal || 0));
  const pct = safeTotal > 0 ? Math.floor((safeDone / safeTotal) * 100) : 0;
  const isEs = isSpanish();
  if (els.sceneLoaderTitle && title) els.sceneLoaderTitle.textContent = title;
  if (els.sceneLoaderFill) els.sceneLoaderFill.style.width = `${pct}%`;
  if (els.sceneLoaderBar) els.sceneLoaderBar.setAttribute("aria-valuenow", String(pct));
  if (els.sceneLoaderCount) {
    els.sceneLoaderCount.textContent = t("sceneLoader.partsCount", {
      done: safeDone,
      total: safeTotal,
    });
  }
  if (els.sceneLoaderPct) els.sceneLoaderPct.textContent = `${pct}%`;
  if (els.canvas) {
    if (wasHidden) {
      restoreCanvasFocusAfterLoader = document.activeElement === els.canvas;
      if (restoreCanvasFocusAfterLoader) {
        els.canvas.blur();
      }
    }
    els.canvas.inert = true;
    els.canvas.setAttribute("tabindex", "-1");
  }
  els.sceneLoader.hidden = false;

  const effectiveTitle = translateViewerText(
    title ||
      (els.sceneLoaderTitle ? els.sceneLoaderTitle.textContent : "") ||
      (isEs ? "Cargando la escena 3D…" : "Loading 3D scene…"),
  );
  const milestone = Math.floor(pct / 25) * 25;
  sceneLoaderAnnounceState.total = safeTotal;
  sceneLoaderAnnounceState.title = effectiveTitle;

  if (!sceneLoaderAnnounceState.active) {
    sceneLoaderAnnounceState.active = true;
    sceneLoaderAnnounceState.lastMilestone = milestone;
    if (safeTotal > 0 && pct >= 100) {
      announceViewerStatus(
        isEs
          ? `Carga completa: ${safeDone} / ${safeTotal} piezas (100%).`
          : `Loading complete: ${safeDone} / ${safeTotal} parts (100%).`,
      );
    } else if (safeTotal > 0) {
      announceViewerStatus(
        isEs
          ? `${effectiveTitle} (${safeDone} / ${safeTotal} piezas, ${pct}%).`
          : `${effectiveTitle} (${safeDone} / ${safeTotal} parts, ${pct}%).`,
      );
    } else {
      announceViewerStatus(effectiveTitle);
    }
    return;
  }

  if (milestone >= 25 && milestone > sceneLoaderAnnounceState.lastMilestone) {
    sceneLoaderAnnounceState.lastMilestone = milestone;
    if (milestone >= 100) {
      announceViewerStatus(
        isEs
          ? `Carga completa: ${safeDone} / ${safeTotal} piezas (100%).`
          : `Loading complete: ${safeDone} / ${safeTotal} parts (100%).`,
      );
    } else {
      announceViewerStatus(
        isEs
          ? `Progreso de carga: ${pct}% (${safeDone} / ${safeTotal} piezas).`
          : `Loading progress: ${pct}% (${safeDone} / ${safeTotal} parts).`,
      );
    }
  }
}

function hideSceneLoader({ announceComplete = false } = {}) {
  if (!els.sceneLoader) return;
  els.sceneLoader.hidden = true;
  const shouldRestoreFocus = restoreCanvasFocusAfterLoader;
  restoreCanvasFocusAfterLoader = false;
  if (els.canvas) {
    els.canvas.inert = false;
    els.canvas.setAttribute("tabindex", "0");
    if (shouldRestoreFocus && !els.canvas.hidden && document.activeElement === document.body) {
      els.canvas.focus();
    }
  }
  if (
    announceComplete &&
    sceneLoaderAnnounceState.active &&
    sceneLoaderAnnounceState.lastMilestone < 100
  ) {
    const isEs = isSpanish();
    const total = sceneLoaderAnnounceState.total;
    announceViewerStatus(
      total > 0
        ? isEs
          ? `Carga completa: ${total} / ${total} piezas (100%).`
          : `Loading complete: ${total} / ${total} parts (100%).`
        : isEs
          ? "Carga completa."
          : "Loading complete.",
    );
  }
  sceneLoaderAnnounceState.active = false;
  sceneLoaderAnnounceState.lastMilestone = -1;
  sceneLoaderAnnounceState.total = 0;
  sceneLoaderAnnounceState.title = "";
}

function setModelControlsEnabled(enabled) {
  const controls = [
    els.edgesBtn,
    els.wireBtn,
    els.xrayBtn,
    els.hlrBtn,
    els.shadingBtn,
    els.materialBtn,
    ...Object.values(els.viewButtons),
    els.projectionBtn,
    els.upZBtn,
    els.upYBtn,
    els.upFlipBtn,
    els.orbitModeBtn,
    els.bboxBtn,
    els.savePngBtn,
    els.reviewBtn,
    els.sectionBtn,
    els.measureBtn,
    els.shareBtn,
    els.saveViewBtn,
  ];
  for (const btn of controls) {
    if (btn) btn.disabled = !enabled;
  }
}

function showIngestWarning(message) {
  if (!els.ingestWarning || !els.ingestWarningText) return;
  if (!message) {
    clearIngestWarning();
    return;
  }
  els.ingestWarningText.textContent = message;
  els.ingestWarning.hidden = false;
}

function clearIngestWarning() {
  if (!els.ingestWarning || !els.ingestWarningText) return;
  els.ingestWarningText.textContent = "";
  els.ingestWarning.hidden = true;
}

if (els.ingestWarningDismiss) {
  els.ingestWarningDismiss.addEventListener("click", clearIngestWarning);
}

let lastSubmittedUrlInput = "";
let lastLoadedStatusText = "";

function showRemoteFetchError(message) {
  if (!els.remoteFetchError || !els.remoteFetchErrorText) return;
  if (!message) {
    clearRemoteFetchError();
    return;
  }
  els.remoteFetchErrorText.textContent = message;
  els.remoteFetchError.hidden = false;
}

function clearRemoteFetchError() {
  if (!els.remoteFetchError || !els.remoteFetchErrorText) return;
  els.remoteFetchErrorText.textContent = "";
  els.remoteFetchError.hidden = true;
}

if (els.remoteFetchErrorDismiss) {
  els.remoteFetchErrorDismiss.addEventListener("click", clearRemoteFetchError);
}
if (els.remoteFetchErrorEdit) {
  els.remoteFetchErrorEdit.addEventListener("click", () => {
    openUrlModal(els.remoteFetchErrorEdit, { prefillText: lastSubmittedUrlInput });
  });
}

function hasActiveScene() {
  return Boolean(
    meshObject ||
    displayGroup ||
    (assemblyScene && assemblyScene.root && assemblyScene.root.children.length > 0),
  );
}

function clearScene() {
  clearRemoteFetchError();
  hideSceneLoader();
  setExport(null);
  clearMassProperties();
  disposeBoundingBoxOverlay();
  clearBoundingBoxReadout();
  setModelControlsEnabled(false);
  for (const obj of [meshObject, edgesObject, curveGroup, displayGroup]) {
    if (!obj) continue;
    scene.remove(obj);
    obj.traverse((child) => {
      if (child.geometry) child.geometry.dispose();
      if (child.material && child.material !== hlrMaterial) child.material.dispose();
    });
  }
  if (viewportContextMenu) viewportContextMenu.close();
  if (bodySelectionMaterial && typeof bodySelectionMaterial.dispose === "function") {
    bodySelectionMaterial.dispose();
  }
  bodySelectionMaterial = null;
  selectedBodyIndex = null;
  isolatedBodyIndex = null;
  if (solidMaterial && solidMaterial !== hlrMaterial) {
    solidMaterial.dispose();
  }
  solidMaterial = null;
  meshObject = null;
  edgesObject = null;
  curveGroup = null;
  displayGroup = null;
  bodiesComponents = null;
  bodiesDom = null;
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
  if (typeof sectionState !== "undefined" && sectionState) {
    sectionState.open = false;
    resetSectionState(sectionState);
  }
  if (els.sectionBtn) {
    els.sectionBtn.setAttribute("aria-pressed", "false");
    els.sectionBtn.setAttribute("aria-expanded", "false");
  }
  if (els.sectionPanel) els.sectionPanel.hidden = true;
  renderer.clippingPlanes = [];
  if (typeof syncSectionUI === "function") {
    try {
      syncSectionUI(currentFit());
    } catch {
      // Ignore if called before section controls are bound.
    }
  }
  if (typeof clearShareMsg === "function") clearShareMsg();
  if (typeof resetSavedViewsPanel === "function") resetSavedViewsPanel();
  if (els.searchInput) els.searchInput.value = "";
  if (els.searchCount) els.searchCount.textContent = "";
  measuring = false;
  reticleAimMode = false;
  reticleNdc = { x: 0, y: 0 };
  if (els.measureBtn) els.measureBtn.setAttribute("aria-pressed", "false");
  if (els.measureTools) els.measureTools.hidden = true;
  if (els.canvas) els.canvas.classList.remove("measuring");
  if (typeof setReticleAimMode === "function") setReticleAimMode(false);
  if (typeof clearMeasure === "function") clearMeasure();
  if (typeof clearReviewSession === "function") clearReviewSession();
  if (typeof sectionHelperGroup !== "undefined" && sectionHelperGroup) {
    sectionHelperGroup.visible = false;
  }
  shareSource = null;
  requestRender();
}

/* ---- rendering the decoded result (Part Mode) ---- */

/**
 * Split vertex normals at sharp creases (> creaseDeg) while keeping smooth
 * shading across curved CAD surfaces (cylinders, fillets, bodywork).
 * Optionally attaches per-triangle native CATIA RGB colors (Uint8Array, 3 B/tri).
 */
function buildCreaseGeometry(vertices, triangles, creaseDeg = CREASE_ANGLE_DEG, triColors = null) {
  const { positions, normals, colors, indices } = buildCreaseBuffers(
    vertices,
    triangles,
    creaseDeg,
    triColors,
  );
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  if (normals) {
    g.setAttribute("normal", new THREE.BufferAttribute(normals, 3));
  }
  if (colors) {
    g.setAttribute("color", new THREE.BufferAttribute(colors, 3));
  }
  g.setIndex(new THREE.BufferAttribute(indices, 1));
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
  const xrayOn = Boolean(displaySettings.xrayEnabled);
  const xrayAlpha = displaySettings.xrayOpacity / 100;
  solidMaterial = new THREE.MeshStandardMaterial({
    color: useVertColors ? 0xffffff : preset.color,
    vertexColors: useVertColors,
    metalness: preset.metalness,
    roughness: preset.roughness,
    wireframe: showWireframe,
    flatShading: showEvenShading,
    transparent: xrayOn,
    opacity: xrayOn ? xrayAlpha : 1.0,
    depthWrite: !xrayOn,
    side: THREE.DoubleSide, // open shells are legitimate (G3 F6)
  });
  // A Group holding the surface mesh(es): one mesh when the Bodies
  // labeling is pending or finds a single visual component, one mesh
  // per component once a multi-component labeling lands (each with its
  // own draw range over the shared attributes — no duplicated data).
  meshObject = new THREE.Group();
  const surface = new THREE.Mesh(geometry, showHiddenLine ? hlrMaterial : solidMaterial);
  surface.name = "surface";
  surface.renderOrder = 0;
  meshObject.add(surface);
  scene.add(meshObject);

  // The CATIA-style crease-edge overlay (2026-11-21): dark subtle lines
  // along face pairs meeting past 25 degrees (EdgesGeometry's threshold
  // angle), on by default next to the Wireframe toggle. A sibling
  // object, not a child: the mesh's DoubleSide shading is untouched and
  // the overlay disposes with the file's scene (clearScene). Hidden
  // while a Bodies component is toggled off (the overlay has no
  // per-component ranges; it comes back at full visibility).
  const edgesGeometry = new THREE.EdgesGeometry(geometry, displaySettings.creaseAngleDeg);
  edgesObject = new THREE.LineSegments(
    edgesGeometry,
    new THREE.LineBasicMaterial({
      color: resolveEffectiveEdgeColor(
        displaySettings.edgeColor,
        resolvedBackground,
        displaySettings.renderMode,
      ),
      transparent: true,
      opacity: computeXrayEdgeOpacity(xrayOn, xrayAlpha),
    }),
  );
  edgesObject.renderOrder = 1;
  edgesObject.visible = showEdges || showHiddenLine;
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
  refreshOriginAxes(sceneBounds.radius);
  refreshReferenceGrid(sceneBounds.radius);
  orbit.setPreset("iso", {
    center: sceneBounds.center,
    radius: sceneBounds.radius,
  });
  labelBodies(geometry, (vertices.length / 3) | 0, triangles, vertices);
  syncBoundingBoxOverlay();
  requestRender();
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

async function labelBodies(geometry, weldedVertCount, weldedIndices, rawVertices = null) {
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
    const compMetrics = await computeComponentMetrics(
      rawVertices || positionAttr.array,
      weldedIndices || indexAttr.array,
      result.labels,
      result.count,
    );
    if (epoch !== bodiesEpoch || !meshObject) return;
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
      const mesh = new THREE.Mesh(compGeometry, showHiddenLine ? hlrMaterial : solidMaterial);
      mesh.name = `body-${k}`;
      mesh.renderOrder = 0;
      mesh.visible = true;
      meshObject.add(mesh);
      const cm = compMetrics[k] || null;
      return {
        mesh,
        triangles: range.triangles,
        visible: true,
        boundingBox: cm ? cm.boundingBox : null,
        dimensions: cm ? cm.dimensions : null,
        surfaceArea: cm ? cm.surfaceArea : null,
      };
    });
    refreshEdgesVisibility();
    requestRender();
  }
  selectedBodyIndex = null;
  isolatedBodyIndex = null;
  syncBodiesState();
  renderBodiesPanel();
  publishState();
}

function getBodySelectionMaterial() {
  if (!bodySelectionMaterial) {
    bodySelectionMaterial = new THREE.MeshStandardMaterial({
      color: 0xc84b31,
      emissive: 0x3d140c,
      emissiveIntensity: 0.25,
      metalness: 0.1,
      roughness: 0.45,
      wireframe: showWireframe,
      flatShading: showEvenShading,
      side: THREE.DoubleSide,
    });
  } else {
    bodySelectionMaterial.wireframe = showWireframe;
    if (bodySelectionMaterial.flatShading !== showEvenShading) {
      bodySelectionMaterial.flatShading = showEvenShading;
      bodySelectionMaterial.needsUpdate = true;
    }
  }
  return bodySelectionMaterial;
}

function computeBodyBounds(comp) {
  if (!comp || !comp.mesh || !comp.mesh.geometry) return null;
  if (comp.boundingSphere) return comp.boundingSphere;
  const geom = comp.mesh.geometry;
  const pos = geom.getAttribute("position");
  const idx = geom.getIndex();
  if (!pos) return null;
  const box = new THREE.Box3();
  const v = new THREE.Vector3();
  if (idx) {
    const arr = idx.array;
    for (let i = 0; i < idx.count; i++) {
      const vi = arr[i];
      v.set(pos.getX(vi), pos.getY(vi), pos.getZ(vi));
      box.expandByPoint(v);
    }
  } else {
    for (let i = 0; i < pos.count; i++) {
      v.set(pos.getX(i), pos.getY(i), pos.getZ(i));
      box.expandByPoint(v);
    }
  }
  if (box.isEmpty()) return null;
  if (comp.mesh.matrixWorld) {
    comp.mesh.updateMatrixWorld(true);
    box.applyMatrix4(comp.mesh.matrixWorld);
  }
  const sphere = new THREE.Sphere();
  box.getBoundingSphere(sphere);
  comp.boundingSphere = {
    center: sphere.center.clone(),
    radius: Math.max(sphere.radius, 1e-4),
  };
  return comp.boundingSphere;
}

function frameBody(index) {
  if (bodiesComponents && bodiesComponents[index]) {
    const bounds = computeBodyBounds(bodiesComponents[index]);
    if (bounds) {
      orbit.frame(bounds.center, bounds.radius);
      requestRender();
      publishState();
      return true;
    }
  }
  const fit = currentFit();
  orbit.frame(fit.center, Math.max(fit.radius, 1e-6));
  requestRender();
  publishState();
  return true;
}

function syncBodiesState() {
  if (!bodiesComponents) {
    viewerState.bodies = {
      count: 1,
      components: [],
      allVisible: true,
      measuring: false,
      selectedIndex: selectedBodyIndex,
      isolatedIndex: isolatedBodyIndex,
    };
    return;
  }
  const allVisible = bodiesComponents.every((c) => c.visible);
  viewerState.bodies = {
    count: bodiesComponents.length,
    components: bodiesComponents.map((comp) => ({
      triangles: comp.triangles,
      visible: comp.visible,
      dimensions: comp.dimensions,
      surfaceArea: comp.surfaceArea,
    })),
    allVisible,
    measuring: false,
    selectedIndex: selectedBodyIndex,
    isolatedIndex: isolatedBodyIndex,
  };
}

function selectBody(index, { frame = false, scroll = false } = {}) {
  if (bodiesComponents) {
    for (const comp of bodiesComponents) {
      if (comp.mesh && solidMaterial) comp.mesh.material = solidMaterial;
    }
  } else if (meshObject && solidMaterial) {
    for (const child of meshObject.children) {
      if (child.isMesh) child.material = solidMaterial;
    }
  }

  if (index === null || index === undefined || index < 0) {
    selectedBodyIndex = null;
  } else if (bodiesComponents && bodiesComponents[index]) {
    selectedBodyIndex = index;
    bodiesComponents[index].mesh.material = getBodySelectionMaterial();
    if (scroll && bodiesDom && bodiesDom.rows[index] && bodiesDom.rows[index].row.scrollIntoView) {
      bodiesDom.rows[index].row.scrollIntoView({ block: "nearest" });
    }
    if (frame) {
      frameBody(index);
    }
  } else if (!bodiesComponents && index === 0 && meshObject) {
    selectedBodyIndex = 0;
    for (const child of meshObject.children) {
      if (child.isMesh) {
        child.material = getBodySelectionMaterial();
        break;
      }
    }
    if (frame) {
      const fit = currentFit();
      orbit.frame(fit.center, Math.max(fit.radius, 1e-6));
    }
  } else {
    selectedBodyIndex = null;
  }

  syncBodiesState();
  renderBodiesPanel();
  requestRender();
  publishState();
}

function setBodyVisibility(index, visible) {
  if (bodiesComponents && bodiesComponents[index]) {
    const comp = bodiesComponents[index];
    comp.visible = !!visible;
    comp.mesh.visible = comp.visible;
    if (!comp.visible && selectedBodyIndex === index) {
      if (solidMaterial) comp.mesh.material = solidMaterial;
      selectedBodyIndex = null;
    }
    if (isolatedBodyIndex !== null) {
      const stillIsolated = bodiesComponents.every((c, i) => (i === isolatedBodyIndex ? c.visible : !c.visible));
      if (!stillIsolated) isolatedBodyIndex = null;
    }
    refreshEdgesVisibility();
    syncBodiesState();
    renderBodiesPanel();
    requestRender();
    publishState();
    return;
  }
  if (!bodiesComponents && index === 0 && meshObject) {
    for (const child of meshObject.children) {
      if (child.isMesh) {
        child.visible = !!visible;
        if (!visible && selectedBodyIndex === 0) {
          if (solidMaterial) child.material = solidMaterial;
          selectedBodyIndex = null;
        }
      }
    }
    if (edgesObject) edgesObject.visible = showEdges && !!visible;
    if (!visible) isolatedBodyIndex = null;
    syncBodiesState();
    requestRender();
    publishState();
  }
}

function isolateBody(index) {
  if (bodiesComponents && bodiesComponents[index]) {
    if (isolatedBodyIndex === index) {
      isolatedBodyIndex = null;
      for (const comp of bodiesComponents) {
        comp.visible = true;
        comp.mesh.visible = true;
      }
      refreshEdgesVisibility();
      syncBodiesState();
      renderBodiesPanel();
      requestRender();
      publishState();
      return;
    }
    isolatedBodyIndex = index;
    for (let i = 0; i < bodiesComponents.length; i++) {
      const vis = i === index;
      bodiesComponents[i].visible = vis;
      bodiesComponents[i].mesh.visible = vis;
    }
    refreshEdgesVisibility();
    frameBody(index);
    syncBodiesState();
    renderBodiesPanel();
    requestRender();
    publishState();
    return;
  }
  if (!bodiesComponents && index === 0 && meshObject) {
    if (isolatedBodyIndex === 0) {
      isolatedBodyIndex = null;
    } else {
      isolatedBodyIndex = 0;
      for (const child of meshObject.children) {
        if (child.isMesh) child.visible = true;
      }
      if (edgesObject) edgesObject.visible = showEdges;
      const fit = currentFit();
      orbit.frame(fit.center, Math.max(fit.radius, 1e-6));
    }
    syncBodiesState();
    requestRender();
    publishState();
  }
}

function showAllBodies({ focusFirst = false } = {}) {
  isolatedBodyIndex = null;
  if (bodiesComponents) {
    for (const comp of bodiesComponents) {
      comp.visible = true;
      comp.mesh.visible = true;
    }
    refreshEdgesVisibility();
    syncBodiesState();
    renderBodiesPanel();
    if (focusFirst) {
      const firstToggle = bodiesDom && bodiesDom.rows[0]
        ? bodiesDom.rows[0].toggle
        : els.bodiesList.querySelector("button.body-toggle");
      if (firstToggle) firstToggle.focus();
    }
  } else if (meshObject) {
    for (const child of meshObject.children) {
      if (child.isMesh) child.visible = true;
    }
    if (edgesObject) edgesObject.visible = showEdges;
    syncBodiesState();
  }
  requestRender();
  publishState();
}

function refreshEdgesVisibility() {
  if (!edgesObject) return;
  const allVisible = !bodiesComponents || bodiesComponents.every((comp) => comp.visible);
  edgesObject.visible = (showEdges || showHiddenLine) && allVisible;
}

function renderBodiesPanel() {
  if (!els.bodiesPanel || !els.bodiesList) return;
  const state = viewerState.bodies;
  if (!state || (!state.measuring && (!state.components || state.count < 2))) {
    els.bodiesPanel.hidden = true;
    els.bodiesList.innerHTML = "";
    bodiesDom = null;
    return;
  }
  els.bodiesPanel.hidden = false;
  if (state.measuring) {
    // Only reachable while the chunked labeling is still yielding
    // across frames (a Dodge-scale mesh): tiny meshes finish inside
    // the same task, before the next paint.
    els.bodiesList.innerHTML = `<p class="dim">${escapeHtml(t("bodies.measuring"))}</p>`;
    bodiesDom = null;
    return;
  }
  const count = bodiesComponents.length;
  if (!bodiesDom || bodiesDom.epoch !== bodiesEpoch || bodiesDom.count !== count) {
    const rows = [];
    const frag = document.createDocumentFragment();
    for (let k = 0; k < count; k++) {
      const comp = bodiesComponents[k];
      const row = document.createElement("div");
      row.className = "body-row";
      row.dataset.body = String(k);
      row.setAttribute("aria-selected", "false");

      const infoEl = document.createElement("div");
      infoEl.className = "body-info";

      const topEl = document.createElement("div");
      topEl.className = "body-top";

      const nameEl = document.createElement("span");
      nameEl.className = "body-name";
      nameEl.textContent = t("bodies.component", { n: k + 1 });
      topEl.appendChild(nameEl);

      const triEl = document.createElement("span");
      triEl.className = "body-tri-count dim";
      triEl.textContent = t("bodies.triCount", {
        count: comp.triangles,
        formatted: comp.triangles.toLocaleString("en"),
      });
      topEl.appendChild(triEl);

      infoEl.appendChild(topEl);

      let metricsEl = null;
      if ((comp.boundingBox || comp.dimensions) && Number.isFinite(comp.surfaceArea)) {
        metricsEl = document.createElement("div");
        metricsEl.className = "body-metrics";
        const bbox = comp.boundingBox || { min: [0, 0, 0], max: comp.dimensions };
        metricsEl.textContent = `${formatExtents(bbox, displayUnit)} · ${formatArea(comp.surfaceArea, displayUnit)}`;
        infoEl.appendChild(metricsEl);
      }

      row.appendChild(infoEl);

      const actionsEl = document.createElement("div");
      actionsEl.className = "body-actions";

      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "body-toggle";
      toggle.dataset.body = String(k);
      toggle.setAttribute("aria-label", t("bodies.showComponentAria", { n: k + 1 }));
      toggle.textContent = t("bodies.show");
      actionsEl.appendChild(toggle);

      const isoBtn = document.createElement("button");
      isoBtn.type = "button";
      isoBtn.className = "body-isolate";
      isoBtn.dataset.body = String(k);
      isoBtn.setAttribute("aria-label", `Isolate Component ${k + 1}`);
      isoBtn.setAttribute("aria-pressed", "false");
      isoBtn.textContent = "Isolate";
      actionsEl.appendChild(isoBtn);

      const fitBtn = document.createElement("button");
      fitBtn.type = "button";
      fitBtn.className = "body-fit";
      fitBtn.dataset.body = String(k);
      fitBtn.setAttribute("aria-label", `Fit Component ${k + 1} to window`);
      fitBtn.textContent = "Fit";
      actionsEl.appendChild(fitBtn);

      row.appendChild(actionsEl);
      frag.appendChild(row);
      rows.push({ row, toggle, isoBtn, fitBtn, metricsEl });
    }

    const showAllBtn = document.createElement("button");
    showAllBtn.type = "button";
    showAllBtn.id = "bodies-show-all";
    showAllBtn.className = "bodies-show-all";
    showAllBtn.textContent = t("bodies.showAll");
    frag.appendChild(showAllBtn);

    els.bodiesList.replaceChildren(frag);
    bodiesDom = { epoch: bodiesEpoch, count, rows, showAllBtn };
  }

  for (let k = 0; k < count; k++) {
    const comp = bodiesComponents[k];
    const entry = bodiesDom.rows[k];
    const isSel = selectedBodyIndex === k;
    const isIso = isolatedBodyIndex === k;
    entry.row.classList.toggle("body-hidden", !comp.visible);
    entry.row.classList.toggle("selected", isSel);
    entry.row.setAttribute("aria-selected", isSel ? "true" : "false");
    entry.toggle.setAttribute("aria-pressed", comp.visible ? "true" : "false");
    entry.isoBtn.setAttribute("aria-pressed", isIso ? "true" : "false");
    if (entry.metricsEl && (comp.boundingBox || comp.dimensions) && Number.isFinite(comp.surfaceArea)) {
      const bbox = comp.boundingBox || { min: [0, 0, 0], max: comp.dimensions };
      entry.metricsEl.textContent = `${formatExtents(bbox, displayUnit)} · ${formatArea(comp.surfaceArea, displayUnit)}`;
    }
  }
  bodiesDom.showAllBtn.hidden = !!state.allVisible;
}

function updateAssemblySizeReadout() {
  if (!els.sizeReadout) return;
  const box = assemblyScene.catiaBoundingBox;
  if (!box || box.isEmpty()) {
    els.sizeReadout.textContent = "";
    return;
  }
  const b = bboxFromBox3(box);
  els.sizeReadout.textContent = b ? formatSizeReadout(b, displayUnit) : "";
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
  refreshOriginAxes(sceneBounds.radius);
  refreshReferenceGrid(sceneBounds.radius);
  orbit.setPreset("iso", {
    center: sceneBounds.center,
    radius: sceneBounds.radius,
  });
  syncBoundingBoxOverlay();
  requestRender();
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
  requestRender();
}

/* ---- panels ---- */

function setStatus(text) {
  els.status.textContent = text;
}

/* ---- Multi-format export and size readout (part + assembly) ----
   All export serialization runs locally in the browser (site/viewer/export.js):
   nothing is uploaded. Coordinates stay in native file units (most likely mm). */
var lastExport = null; // var: clearScene may run before this line

function bboxFromBox3(box) {
  if (!box || box.isEmpty()) return null;
  return {
    min: [box.min.x, box.min.y, box.min.z],
    max: [box.max.x, box.max.y, box.max.z],
  };
}

function updateSizeReadout() {
  if (!els.sizeReadout) return;
  const b = (lastExport && lastExport.bbox) ||
    (viewerState.mode === "assembly" ? bboxFromBox3(assemblyScene.catiaBoundingBox) : null);
  els.sizeReadout.textContent = b ? formatSizeReadout(b, displayUnit) : "";
}

function collectCurrentExport(scope = "entire") {
  if (!lastExport) return null;
  if (lastExport.mode === "assembly") {
    return collectExportScene({
      mode: "assembly",
      modelName: lastExport.name,
      assemblyScene,
      scope,
    });
  }
  return collectExportScene({
    mode: "part",
    modelName: lastExport.name,
    meshObject,
    bodiesComponents,
    partFallback: lastExport,
    scope,
  });
}

const overlayController = createOverlayController();

const exportDialog = createExportDialog({
  modal: els.exportModal,
  triggerBtn: els.exportBtn,
  collectScene: collectCurrentExport,
  overlayController,
  announceStatus: announceViewerStatus,
});

function setExport(next) {
  lastExport = next;
  if (!next && exportDialog && exportDialog.isOpen()) {
    exportDialog.close();
  }
  if (els.exportBtn) els.exportBtn.disabled = !next;
  updateSizeReadout();
}

function setAssemblyExport(name) {
  const probe = collectExportScene({
    mode: "assembly",
    modelName: name,
    assemblyScene,
    scope: "entire",
  });
  if (probe.triangleCount > 0) {
    setExport({
      mode: "assembly",
      name,
      bbox: bboxFromBox3(assemblyScene.catiaBoundingBox),
    });
  } else {
    setExport(null);
  }
}

if (els.exportBtn) {
  els.exportBtn.addEventListener("click", () => {
    if (!lastExport) return;
    exportDialog.open(els.exportBtn);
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

function fmtSize(bbox) {
  if (!isUsableBbox(bbox)) return "—";
  const d = [0, 1, 2].map((i) => {
    const span = Math.abs(bbox.max[i] - bbox.min[i]);
    return String(Number(span.toFixed(1)));
  });
  return `${d[0]} × ${d[1]} × ${d[2]} mm`;
}

function fmtFileSize(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) {
    const kb = n / 1024;
    return `${kb < 10 ? kb.toFixed(1) : Math.round(kb)} KB`;
  }
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function fmtFileKind(kind) {
  if (kind === "part") return t("meta.kindPart");
  if (kind === "product") return t("meta.kindAssembly");
  return kind || "—";
}

function renderGate(summary) {
  const record = scoreExport(summary);
  const passed = record.status === "pass";
  const badge = passed ? "pill good" : "pill bad";
  const statusLabel = passed ? t("gate.ready") : t("gate.checkFailed");
  const enAttr = enLangAttr();
  const failed = record.failed_check
    ? `<div class="kv"><span>${escapeHtml(t("gate.issue"))}</span><code>${escapeHtml(record.failed_check)}</code></div>`
    : "";
  const warnings = (summary.warnings || [])
    .map((w) => `<li${enAttr}>${escapeHtml(w.detail || w.class)}</li>`)
    .join("");
  const rawWarnings = (summary.warnings || [])
    .map((w) => `<li${enAttr}><code>${escapeHtml(w.class)}</code> — ${escapeHtml(w.detail)}</li>`)
    .join("");
  els.gate.innerHTML = `
    <div class="kv"><span>${escapeHtml(t("gate.status"))}</span><span class="${badge}">${escapeHtml(statusLabel)}</span></div>
    ${failed}
    <div class="kv"><span>${escapeHtml(t("gate.vertices"))}</span><code>${record.vertex_count.toLocaleString("en-US")}</code></div>
    <div class="kv"><span>${escapeHtml(t("gate.triangles"))}</span><code>${record.triangle_count.toLocaleString("en-US")}</code></div>
    <div class="kv"><span>${escapeHtml(t("gate.size"))}</span><code>${fmtSize(record.bounding_box)}</code></div>
    ${warnings ? `<div class="kv"><span>${escapeHtml(t("gate.warnings"))}</span></div><ul class="warns">${warnings}</ul>` : ""}
    <details class="tech-details">
      <summary>${escapeHtml(t("tech.details"))}</summary>
      <div class="tech-details-body">
        <p class="dim">${t("gate.specMirror", { fn: "<code>_score_export</code>" })}</p>
        <div class="kv"><span>${escapeHtml(t("gate.gateStatus"))}</span><code>${escapeHtml(record.status)}</code></div>
        ${record.failed_check ? `<div class="kv"><span>${escapeHtml(t("gate.failedCheck"))}</span><code>${escapeHtml(record.failed_check)}</code></div>` : ""}
        <div class="kv"><span>${escapeHtml(t("gate.degenerate"))}</span><code>${record.degenerate_triangle_count}</code> <span class="dim">${escapeHtml(t("gate.maxDegenerate", { max: MAX_DEGENERATE_TRIANGLES }))}</span></div>
        <div class="kv"><span>${escapeHtml(t("gate.boundingBox"))}</span><code>${fmtBbox(record.bounding_box)}</code></div>
        ${rawWarnings ? `<div class="kv"><span>${escapeHtml(t("gate.warnings"))}</span></div><ul class="warns">${rawWarnings}</ul>` : ""}
      </div>
    </details>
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
  const note = "Mesh is viewable, but some surfaces were skipped or estimated.";
  els.qualityBadge.innerHTML = badges.length
    ? badges.map((b) => `<span class="q ${b.kind}" title="${escapeHtml(b.title)}">${escapeHtml(b.text)}</span>`).join("") +
      `<span class="q-note">${note}</span>`
    : "";
  if (badges.length) {
    const parts = badges.map((b) => translateViewerText(b.text));
    parts.push(translateViewerText(note));
    announceViewerStatus(parts.join(". "));
  }
}

function clearGate() {
  renderQualityBadge(null);
  if (els.gate) {
    els.gate.innerHTML = `<p class="dim">No mesh available — the file could not be decoded.</p>`;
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
        `<li><button type="button" class="feature-row" data-type="${escapeHtml(feature.type)}" ` +
        `data-count="${feature.count}" data-offset="${feature.first_offset}" aria-pressed="false">` +
        `<span class="feature-type">${escapeHtml(feature.type)}</span>` +
        `<span class="feature-count">${feature.count}</span></button></li>`,
    )
    .join("");
  const badge = hasGeometry
    ? ""
    : `<div class="feature-head"><span class="feature-badge">${escapeHtml(t("feature.noGeometry"))}</span></div>`;
  els.featureTree.innerHTML = `
    ${badge}
    <ul class="feature-list">
      ${rows || `<li class="feature-row dim"><span class="feature-type">${escapeHtml(t("feature.noneFound"))}</span></li>`}
    </ul>
    <p class="feature-note dim">${escapeHtml(t("feature.recordCountNote", { count: tree.feature_names }))}</p>
    <details class="tech-details">
      <summary>${escapeHtml(t("tech.details"))}</summary>
      <div class="tech-details-body">
        <div class="kv"><span>${escapeHtml(t("feature.mode"))}</span><code>feature-tree-only</code></div>
        <div class="kv"><span>CATPrtCont</span><code>${tree.containers.catprtcont}</code></div>
        <p class="feature-note dim">${escapeHtml(t("feature.framedRecordNote", { count: tree.feature_names }))}</p>
      </div>
    </details>
  `;
}

/* The feature-row click: toggle the highlight, render the record's
   plain summary and collapsed location detail (byte offset in hex + decimal). */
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
      els.featureDetail.innerHTML = "";
    }
    return;
  }
  button.classList.add("selected");
  button.setAttribute("aria-pressed", "true");
  const type = button.dataset.type;
  const count = Number(button.dataset.count);
  const offset = Number(button.dataset.offset);
  viewerState.featureSelection = { type, count, firstOffset: offset };
  const hexOffset = `0x${offset.toString(16).toUpperCase()}`;
  if (els.featureDetail) {
    els.featureDetail.hidden = false;
    els.featureDetail.innerHTML = `
      <div>${escapeHtml(t("feature.detailSummary", { type, count }))}</div>
      <details class="tech-details">
        <summary>${escapeHtml(t("tech.details"))}</summary>
        <div class="tech-details-body">
          <div class="kv"><span>${escapeHtml(t("feature.firstOffset"))}</span><code>byte ${offset} (${hexOffset})</code></div>
        </div>
      </details>
    `;
  }
  const summary = t("feature.announceSelection", { type, count, offset, hexOffset });
  announceViewerStatus(summary);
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

function renderMeta(doc) {
  if (!els.meta) return;
  const containers = (doc.containers || [])
    .map(
      (c) =>
        `<tr><th scope="row">${escapeHtml(c.name)}</th><td>${escapeHtml(c.parent_name)}</td><td>${c.index}</td></tr>`,
    )
    .join("");
  const trailer = doc.trailer
    ? `A=${doc.trailer.a} G=${doc.trailer.tail_region_length}`
    : "null";
  els.meta.innerHTML = `
    <div class="kv"><span>${escapeHtml(t("meta.document"))}</span><code>${doc.document_name ? escapeHtml(doc.document_name) : "—"}</code></div>
    <div class="kv"><span>${escapeHtml(t("meta.catiaVersion"))}</span><code>${escapeHtml(doc.detected_version || "—")}</code></div>
    <div class="kv"><span>${escapeHtml(t("meta.fileType"))}</span><span>${escapeHtml(fmtFileKind(doc.kind))}</span></div>
    <div class="kv"><span>${escapeHtml(t("meta.fileSize"))}</span><code>${fmtFileSize(doc.file_size)}</code></div>
    <details class="tech-details">
      <summary>${escapeHtml(t("tech.details"))}</summary>
      <div class="tech-details-body">
        <div class="kv"><span>${escapeHtml(t("meta.schema"))}</span><code>v${doc.schema_version}</code></div>
        <div class="kv"><span>${escapeHtml(t("meta.kind"))}</span><code>${escapeHtml(doc.kind)}</code></div>
        <div class="kv"><span>${escapeHtml(t("meta.sizeBytes"))}</span><code>${doc.file_size.toLocaleString("en")} B</code></div>
        <div class="kv"><span>${escapeHtml(t("meta.magic"))}</span><code>${escapeHtml(doc.magic)}</code></div>
        <div class="kv"><span>${escapeHtml(t("meta.trailer"))}</span><code>${escapeHtml(trailer)}</code></div>
        <div class="kv"><span>${escapeHtml(t("meta.containers", { count: (doc.containers || []).length }))}</span></div>
        ${containers ? `<table class="ctable"><caption class="sr">${escapeHtml(t("meta.containerCaption"))}</caption><thead><tr><th scope="col">${escapeHtml(t("meta.colName"))}</th><th scope="col">${escapeHtml(t("meta.colParent"))}</th><th scope="col">${escapeHtml(t("meta.colIdx"))}</th></tr></thead><tbody>${containers}</tbody></table>` : "—"}
      </div>
    </details>
  `;
}

/* What a visitor can try next, by error class (the decoder's own classes;
   prefixes cover their variants). The class itself stays on screen as the
   decoder reports it. */
const VIEWER_NEXT_STEPS = [
  [/^(not-catia|not-a-catpart)/, "This does not look like a CATIA V5 file. Check that it is a .CATPart or .CATProduct saved by CATIA V5, not V4 or 3DEXPERIENCE."],
  [/^truncated/, "The file seems to be cut short. Download or copy it again, then drop it here once more."],
  [/^missing-(product-)?file/, "A file the assembly needs is missing. Drop the .CATProduct together with all its .CATPart files, or a .zip of the whole folder."],
  [/^zip-limit-exceeded/, "This ZIP archive is larger than the browser safety limit. Unzip it on your computer, then drop the .CATProduct and .CATPart files or folder here directly."],
  [/^(empty-mesh|empty-geometry-store|missing-geometry-store|no-surface|no-facet-records|no-evaluable-surface|empty-vertex-pool)/, "The file holds no surface this reader can draw yet. Its details in the panels still apply. If you expected a shape, report it with the file's CATIA version."],
  [/^unsupported-surface/, "This kind of surface is not decoded yet. You can report it; the file itself is not needed."],
  [/^(not-manifold|degenerate)/, "The mesh came out broken. You can report it with the error name above."],
  [/^viewer-init/, "Your browser could not start the decoder. Try an up-to-date Chrome, Firefox, Edge or Safari."],
  [/^flat-assembly-error/, "The submarine preview could not load. Reload the page; if it keeps failing, drop a file of your own instead."],
  [/^webgl-context-lost/, "Wait a moment for the browser to restore the 3D context, or reload the page if it does not recover."],
  [/^sample-fetch-error/, "Check your network connection and try again, or drop a local .CATPart file instead."],
  [/^remote-size-limit/, "The remote download exceeded the browser safety limit (128 MiB per file, 512 MiB total). Download the files locally and open them directly instead."],
  [/^remote-cors-error/, "The hosting server blocked cross-origin browser requests (CORS). Configure the server to send Access-Control-Allow-Origin, or download the file locally and drop it here."],
  ...SHARED_NEXT_STEPS,
];
function nextStep(cls) {
  return resolveNextStep(cls, VIEWER_NEXT_STEPS, "You can report it on GitHub with the error name above; the file itself is not needed.");
}

const ISSUE_REPORT_BASE = "https://github.com/MadManJohnSmith/cardis/issues/new";
const MAX_ISSUE_BODY_LEN = 1500;

function escapeRegExp(str) {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function redactDiagnosticText(text, fileName, documentName) {
  let out = String(text || "");
  const literals = [];
  if (fileName && typeof fileName === "string") {
    literals.push(fileName);
    const stem = fileName.replace(/\.[^./\\]+$/, "");
    if (stem.length >= 3) literals.push(stem);
  }
  if (documentName && typeof documentName === "string" && documentName.length >= 3) {
    literals.push(documentName);
  }
  for (const lit of literals) {
    out = out.replace(new RegExp(escapeRegExp(lit), "gi"), "<redacted>");
  }
  out = out.replace(/file:\/\/[^\s"'`<>]+/gi, "<redacted-path>");
  out = out.replace(/[A-Za-z]:\\[^\s"'`<>]+/g, "<redacted-path>");
  out = out.replace(/(?:\/(?:Users|home|tmp|var|mnt|Volumes|Documents)\/[^\s"'`<>]+)/g, "<redacted-path>");
  out = out.replace(/[^\s"'`<>()[\]{},;:]+\.(?:catpart|catproduct|zip)\b/gi, "<redacted-file>");
  return out;
}

function buildIssueReportUrl(cls, detail, inspect, fileName) {
  const safeCls = String(cls || "unknown");
  const documentName = inspect && typeof inspect.document_name === "string" ? inspect.document_name : null;
  const safeDetail = redactDiagnosticText(detail, fileName, documentName).trim();
  const ua = typeof navigator !== "undefined" && navigator.userAgent ? navigator.userAgent : "";

  const lines = [
    "### Error diagnostics",
    `- **Error class:** \`${safeCls}\``,
  ];
  if (safeDetail) {
    lines.push(`- **Detail:** ${safeDetail}`);
  }
  if (ua) {
    lines.push(`- **User agent:** \`${ua}\``);
  }
  if (inspect && typeof inspect === "object") {
    const meta = [];
    if (inspect.detected_version !== undefined && inspect.detected_version !== null) {
      meta.push(`- **Detected version:** \`${inspect.detected_version}\``);
    }
    if (inspect.kind !== undefined && inspect.kind !== null) {
      meta.push(`- **Kind:** \`${inspect.kind}\``);
    }
    if (inspect.file_size !== undefined && inspect.file_size !== null) {
      meta.push(`- **File size:** ${inspect.file_size} B`);
    }
    if (inspect.schema_version !== undefined && inspect.schema_version !== null) {
      meta.push(`- **Schema version:** ${inspect.schema_version}`);
    }
    if (meta.length > 0) {
      lines.push("", "### Redacted metadata", ...meta);
    }
  }
  lines.push("", "_Local filenames and document names are omitted for privacy._");

  let body = lines.join("\n");
  if (body.length > MAX_ISSUE_BODY_LEN) {
    body = `${body.slice(0, MAX_ISSUE_BODY_LEN - 3)}...`;
  }

  const params = new URLSearchParams({
    title: `Viewer decode failed: ${safeCls}`,
    body,
  });
  return `${ISSUE_REPORT_BASE}?${params.toString()}`;
}

function showError(cls, detail) {
  els.errorPanel.hidden = false;
  els.errorClass.textContent = cls;
  setEnglishLang(els.errorDetail, detail);
  els.errorDetail.textContent = detail;
  const next = document.getElementById("error-next");
  if (next) next.textContent = nextStep(cls);
  if (els.errorReportLink) {
    els.errorReportLink.href = buildIssueReportUrl(
      cls,
      detail,
      viewerState.inspect,
      viewerState.fileName,
    );
  }
  if (els.errorAddMissing) {
    els.errorAddMissing.hidden = !/^missing-/.test(cls || "");
  }
}

function clearError() {
  clearRemoteFetchError();
  els.errorPanel.hidden = true;
  els.errorClass.textContent = "";
  setEnglishLang(els.errorDetail, "");
  els.errorDetail.textContent = "";
  const next = document.getElementById("error-next");
  if (next) next.textContent = "";
  if (els.errorReportLink) {
    els.errorReportLink.href = ISSUE_REPORT_BASE;
  }
  if (els.errorAddMissing) {
    els.errorAddMissing.hidden = true;
  }
}

function refreshToggles(curveCount) {
  els.curveState.textContent = `${curveCount} loop${curveCount === 1 ? "" : "s"}`;
  els.curvesBtn.disabled = curveCount === 0;
  els.curvesBtn.setAttribute("aria-pressed", showCurves ? "true" : "false");
  els.wireBtn.setAttribute("aria-pressed", showWireframe ? "true" : "false");
  if (els.xrayBtn) {
    els.xrayBtn.setAttribute("aria-pressed", displaySettings.xrayEnabled ? "true" : "false");
  }
  if (els.hlrBtn) {
    els.hlrBtn.setAttribute("aria-pressed", showHiddenLine ? "true" : "false");
  }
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
  xrayEnabled: displaySettings.xrayEnabled,
  xrayOpacity: displaySettings.xrayOpacity,
  hiddenLineRemoved: showHiddenLine,
  renderMode: showHiddenLine ? RENDER_MODES.hlr : RENDER_MODES.shaded,
  edgesVisible: true,
  evenShading: false, // flat shading: every fragment shades front-facing
  shading: "smooth", // "smooth" | "flat" (the material state)
  materialPreset: "native", // "native" | "cad-gray"
  gridVisible: showReferenceGrid,
  creaseAngleDeg: displaySettings.creaseAngleDeg,
  displaySettings: { ...displaySettings },
  resolvedBackground,
  view: null, // the CAD-view pose readout (cadviews.js)
  bodies: null, // the visual components (never decoded body boundaries)
  featureSelection: null, // the highlighted feature-census row
  display: null,
  render: null, // the uploaded buffers' readout (publishRenderReadout)
  massProperties: null,
  assembly: null,
};

function publishState() {
  viewerState.curvesVisible = showCurves;
  viewerState.wireframe = showWireframe;
  viewerState.xrayEnabled = displaySettings.xrayEnabled;
  viewerState.xrayOpacity = displaySettings.xrayOpacity;
  viewerState.hiddenLineRemoved = showHiddenLine;
  viewerState.renderMode = showHiddenLine ? RENDER_MODES.hlr : RENDER_MODES.shaded;
  viewerState.edgesVisible = showEdges;
  viewerState.boundingBoxVisible = showBoundingBox;
  viewerState.evenShading = showEvenShading;
  viewerState.shading = showEvenShading ? "flat" : "smooth";
  viewerState.materialPreset = materialPreset;
  viewerState.gridVisible = showReferenceGrid;
  viewerState.creaseAngleDeg = displaySettings.creaseAngleDeg;
  viewerState.displaySettings = { ...displaySettings };
  viewerState.resolvedBackground = resolvedBackground;
  viewerState.view = orbit.readout();
  if (typeof sectionState !== "undefined" && sectionState) {
    viewerState.section = {
      open: sectionState.open,
      showPlanes: sectionState.showPlanes,
      unit: typeof sectionUnit === "string" ? sectionUnit : "mm",
      clippingPlanes: renderer.clippingPlanes.length,
      axes: Object.fromEntries(
        SECTION_AXES.map((axis) => [
          axis,
          {
            enabled: sectionState.axes[axis].enabled,
            flipped: sectionState.axes[axis].flipped,
            slider: sectionState.axes[axis].slider,
            offset: sectionState.axes[axis].offset,
          },
        ]),
      ),
    };
  }
  viewerState.partBatch = activePartBatch
    ? {
        count: activePartBatch.entries.length,
        index: activePartBatch.index,
        activeName: activePartBatch.entries[activePartBatch.index]?.name || null,
        activePath: activePartBatch.entries[activePartBatch.index]?.path || null,
        labels: activePartBatch.labels.slice(),
      }
    : null;
  if (typeof reviewState !== "undefined" && reviewState) {
    viewerState.review = {
      open: reviewState.open,
      placingCallout: reviewState.placingCallout,
      showCallouts: reviewState.showCallouts,
      viewsCount: reviewState.views.length,
      calloutsCount: reviewState.callouts.length,
      activeViewId: reviewState.activeViewId,
      activeCalloutId: reviewState.activeCalloutId,
    };
  }
  window.viewer = viewerState;
}

function isSpanishPage() {
  return !!(document.documentElement && isSpanish());
}

function hasUnresolvedActiveAssembly() {
  return (
    viewerState.mode === "assembly" &&
    activeCatalog !== null &&
    typeof activeCatalog.register === "function" &&
    viewerState.assembly !== null &&
    (Number(viewerState.assembly.unresolvedInstances || 0) > 0 ||
      Number(viewerState.assembly.undecodableInstances || 0) > 0) &&
    viewerState.assembly.kind !== "s42-unique-mesh-view"
  );
}

function updateStageDropOverlayCopy() {
  if (!els.stageDropOverlay) return;
  const isEs = isSpanishPage();
  const missingPartsMode = hasUnresolvedActiveAssembly();
  els.stageDropOverlay.classList.toggle("has-missing-parts", missingPartsMode);
  if (els.stageDropTitle) {
    els.stageDropTitle.textContent = missingPartsMode
      ? isEs
        ? "Suelta para agregar las piezas faltantes a este ensamble"
        : "Drop to add missing parts to this assembly"
      : isEs
        ? "Suelta en cualquier lugar del visor 3D"
        : "Drop anywhere on the 3D stage";
  }
  if (els.stageDropSub) {
    els.stageDropSub.innerHTML = missingPartsMode
      ? isEs
        ? "Suelta los archivos <strong>.CATPart</strong> faltantes o un <strong>.zip</strong> para agregarlos a este ensamble."
        : "Drop missing <strong>.CATPart</strong> files or a <strong>.zip</strong> to add them to this assembly."
      : isEs
        ? "Abre un archivo <strong>.CATPart</strong>, <strong>.CATProduct</strong> o <strong>.zip</strong>."
        : "Open a <strong>.CATPart</strong>, <strong>.CATProduct</strong>, or <strong>.zip</strong> file.";
  }
}

function updateDropCompactPrompt(missingPartCount = 0) {
  const count = Math.max(0, Number(missingPartCount) || 0);
  if (!els.drop) return;
  if (count > 0) {
    els.drop.classList.add("has-missing-parts");
    if (els.dropCompactPrompt) {
      els.dropCompactPrompt.innerHTML =
        `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">` +
        `<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>` +
        `<polyline points="17 8 12 3 7 8"/>` +
        `<line x1="12" y1="3" x2="12" y2="15"/>` +
        `</svg>` +
        `<span>${t("dropCompact.missingParts", { count, token: "<code>.CATPart</code>" })}</span>`;
      els.dropCompactPrompt.hidden = false;
    }
  } else {
    els.drop.classList.remove("has-missing-parts");
    if (els.dropCompactPrompt) {
      els.dropCompactPrompt.innerHTML = "";
      els.dropCompactPrompt.hidden = true;
    }
  }
  updateStageDropOverlayCopy();
}

function resetBeforeDecode(mode, fileName = null, { preservePartBatch = false } = {}) {
  if (!preservePartBatch) {
    clearPartBatch();
  }
  setUIMode(mode);
  els.drop.classList.add("compact");
  updateDropCompactPrompt(0);
  renderQualityBadge(null);
  clearGate();
  clearError();
  clearFeatureTree();
  clearScene();
  if (els.assemblyViewNote) els.assemblyViewNote.hidden = true;
  // Curves belong to the file on screen, whatever mode the next one opens in.
  showCurves = false;
  assemblyScene.setCurvesVisible(false);
  refreshToggles(0);
  viewerState.status = "decoding";
  viewerState.fileName = fileName;
  viewerState.error = null;
  viewerState.gate = null;
  viewerState.summary = null;
  viewerState.inspect = null;
  viewerState.curveCount = 0;
  viewerState.display = null;
  viewerState.render = null;
  viewerState.assembly = null;
  viewerState.bodies = null;
  viewerState.featureSelection = null;
  publishState();
}

function frameAndSnapshotAssembly({ document: doc, catalog, counts, preset = "iso", kind = null }) {
  const sphereData = assemblyScene.computeBoundingSphere("world");
  const radius = Math.max(sphereData.radius, 1e-6);
  refreshOriginAxes(radius);
  refreshReferenceGrid(radius);
  updateAssemblySizeReadout();
  syncBoundingBoxOverlay();
  orbit.setPreset(preset, {
    center: sphereData.center,
    radius: Math.max(sphereData.radius, 1e-6),
  });
  const summaryCounts = {
    total: counts.totalInstances,
    placed: counts.placedInstances,
    identity: counts.identityInstances,
    unresolved: counts.unresolvedInstances,
    undecodable: counts.undecodableInstances,
  };
  const snapshot = {
    document: doc,
    catalog,
    ...(kind ? { kind } : {}),
    totalInstances: counts.totalInstances,
    placedInstances: counts.placedInstances,
    identityInstances: counts.identityInstances,
    unresolvedInstances: counts.unresolvedInstances,
    undecodableInstances: counts.undecodableInstances,
    uniqueGeometries: counts.uniqueGeometries,
    uniqueMeshAllocations: counts.uniqueGeometries,
    counts: summaryCounts,
    tallies: { ...summaryCounts },
    boundingSphere: {
      center: [sphereData.center.x, sphereData.center.y, sphereData.center.z],
      radius: sphereData.radius,
    },
    instances: Array.from(assemblyScene.instances.values()).map((inst) => ({
      instanceName: inst.userData.instanceName,
      partNumber: inst.userData.partNumber,
      status: inst.userData.placementStatus,
      placementStatus: inst.userData.placementStatus,
      classificationDetail: inst.userData.classificationDetail,
      transform: inst.userData.transform,
      isPlacedSpatial: inst.userData.isPlacedSpatial,
      visible: inst.visible,
    })),
  };
  viewerState.assembly = snapshot;
  return snapshot;
}

const ensureWasmReady = createWasmInitializer(init);

/* Optional flat-assembly capture input. The ordinary CATProduct path remains
   unchanged; this accepts a generated manifest whose CATPart meshes already
   use assembly-world coordinates (for legacy products with baked placement).
   Keeping this explicit avoids treating undecodable product placements as
   identity during normal uploads. */
async function loadFlatAssemblyFromQuery() {
  const query = new URLSearchParams(window.location.search);
  const manifestPath = query.get("flatAssembly");
  if (!manifestPath) return false;
  const epoch = nextLoadEpoch();
  const captureMode = query.get("flatCapture") === "1";

  if (!captureMode) {
    els.drop.classList.add("compact");
    showSceneLoader(0, S42_RENDERED_PART_COUNT);
  }
  let loadCompleted = false;
  try {
  const loaded = await loadFlatAssemblyManifest({
    manifestPath,
    baseUrl: window.location.href,
    origin: window.location.origin,
    isCancelled: () => isStaleLoad(epoch),
  });
  if (loaded.cancelled) return false;
  const { manifestUrl, manifest } = loaded;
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

  const { catalog, dispose } = createFlatAssemblyCatalog({
    manifest,
    manifestUrl,
    buildGeometry: buildBufferGeometry,
  });

  let counts;
  try {
    activeCatalog = null;

    resetBeforeDecode("assembly", manifest.title || "flat assembly");
    if (els.explodedToolbar) els.explodedToolbar.hidden = true;
    if (!captureMode) {
      showSceneLoader(0, manifest.instances.length);
    }
    setStatus(`decoding ${manifest.instances.length} assembly parts…`);
    if (captureMode) {
      assemblyScene.setEdges(false);
      showEdges = false;
    }

    if (manifest.instances.some((record) => typeof record?.source_url === "string")) {
      await ensureWasmReady();
      if (isStaleLoad(epoch)) return false;
    }

    counts = await assemblyScene.loadAssembly(manifest, catalog, {
      decodeExport: decode_export,
      orbit,
      autoFrame: true,
      isCancelled: () => isStaleLoad(epoch),
      onProgress: ({ completed, total }) => {
        if (isStaleLoad(epoch)) return;
        const percent = Math.floor((completed / total) * 100);
        if (!captureMode) showSceneLoader(completed, total);
        setStatus(`Loading S42 mesh preview: ${completed}/${total} parts (${percent}%)…`);
        requestRender();
      },
    });
  } finally {
    dispose();
  }
  if (isStaleLoad(epoch) || !counts || counts.cancelled) return false;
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
  const assemblyDoc = normalizeFlatAssemblyDocument(manifest);
  if (assemblyDoc) {
    assemblyUI.setAssembly(assemblyDoc, catalog);
    assemblyUI.setProductList([]);
  }
  if (captureMode) {
    assemblyScene.setEdges(false);
    showEdges = false;
  }
  frameAndSnapshotAssembly({
    document: manifest,
    catalog,
    counts,
    preset: captureMode ? "front" : "iso",
  });
  els.canvas.hidden = false;
  setAssemblyExport(manifest.title || "flat-assembly");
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
  setModelControlsEnabled(true);
  viewerState.status = "loaded";
  if (typeof activateSavedViewsForModel === "function") {
    activateSavedViewsForModel({
      mode: "assembly",
      rootName: manifest.title || "flat-assembly",
      fileName: manifest.title || "flat-assembly",
      flatAssembly: new URLSearchParams(location.search).get("flatAssembly") || manifest.title || "flat-assembly",
    });
  }
  if (typeof applySection === "function") applySection();
  publishState();
  resize();
  loadCompleted = true;
  return true;
  } finally {
    if (!isStaleLoad(epoch)) hideSceneLoader({ announceComplete: loadCompleted });
  }
}

/* The current fit bounds for the standard-view buttons: the mesh's
   bounding sphere in part mode (already computed at build time), the
   scene's world bounding sphere in assembly mode. Camera-only work. */
function currentFit() {
  return computeCurrentFit(viewerState.mode, assemblyScene, sceneBounds, new THREE.Vector3());
}

function fitToWindow({ forceFull = false } = {}) {
  if (!forceFull) {
    if (viewerState.mode === "assembly") {
      const sel = assemblyUI.getSelectedInstance();
      if (sel && sel.instance_name) {
        const sphere = assemblyScene.frameInstance(sel.instance_name, orbit);
        if (sphere) {
          requestRender();
          publishState();
          return;
        }
      }
    } else if (viewerState.mode === "part" && selectedBodyIndex !== null && bodiesComponents && bodiesComponents[selectedBodyIndex]) {
      frameBody(selectedBodyIndex);
      return;
    }
  }
  const fit = currentFit();
  orbit.frame(fit.center, Math.max(fit.radius, 1e-6));
  requestRender();
  publishState();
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
        const targetMat = assemblyScene.getOriginalMaterial(child);
        if (!targetMat) return;
        const instHasCols = !!(child.geometry && child.geometry.getAttribute("color"));
        const useInstCols = instHasCols && materialPreset === "native";
        const targetColor = useInstCols ? 0xffffff : p.color;
        const changed =
          targetMat.color.getHex() !== targetColor ||
          targetMat.vertexColors !== useInstCols ||
          targetMat.metalness !== p.metalness ||
          targetMat.roughness !== p.roughness;
        if (changed) {
          targetMat.color.setHex(targetColor);
          targetMat.vertexColors = useInstCols;
          targetMat.metalness = p.metalness;
          targetMat.roughness = p.roughness;
          targetMat.needsUpdate = true;
        }
      }
    });
  }
  assemblyScene.syncXrayMaterialProperties();
  requestRender();
  publishState();
}

function applyEvenShading(on) {
  showEvenShading = !!on;
  if (solidMaterial) {
    solidMaterial.flatShading = showEvenShading;
    solidMaterial.needsUpdate = true;
  }
  if (bodySelectionMaterial) {
    bodySelectionMaterial.flatShading = showEvenShading;
    bodySelectionMaterial.needsUpdate = true;
  }
  if (assemblyScene.selectionMaterial) {
    assemblyScene.selectionMaterial.flatShading = showEvenShading;
    assemblyScene.selectionMaterial.needsUpdate = true;
  }
  for (const inst of assemblyScene.instances.values()) {
    inst.traverse((child) => {
      if (child.isMesh && child.material) {
        const targetMat = assemblyScene.getOriginalMaterial(child);
        if (targetMat && targetMat.flatShading !== showEvenShading) {
          targetMat.flatShading = showEvenShading;
          targetMat.needsUpdate = true;
        }
      }
    });
  }
  assemblyScene.syncXrayMaterialProperties();
  requestRender();
}

/* ---- loading (Part Mode) ---- */

async function loadFile(file, epoch = nextLoadEpoch(), { preservePartBatch = false } = {}) {
  pendingAssemblyCatalog = null;
  if (!preservePartBatch) {
    activeCatalog = null;
    clearPartBatch();
  }
  resetBeforeDecode("part", file.name, { preservePartBatch });
  setExport(null);
  setStatus(`decoding ${file.name} (${file.size.toLocaleString("en")} B)…`);
  try {
    await ensureWasmReady();
    if (isStaleLoad(epoch)) return;
  } catch (err) {
    if (isStaleLoad(epoch)) return;
    els.canvas.hidden = true;
    viewerState.status = "failed";
    viewerState.error = { error_class: "viewer-init", detail: String(err) };
    showError("viewer-init", String(err));
    setStatus("the viewer failed to initialise");
    publishState();
    return;
  }
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (isStaleLoad(epoch)) return;
  let summary = null;
  let decoded = null;
  let doc = null;
  let exportError = null;
  let inspectError = null;
  try {
    const part = decode_part(bytes);
    decoded = part.export;
    exportError = part.exportError;
    doc = part.inspect;
    inspectError = part.inspectError;
    if (decoded) {
      summary = decoded.summary;
      if (decoded.mass_properties && summary) {
        summary.mass_properties = decoded.mass_properties;
      }
      viewerState.curveCount = decoded.curves.length;
    }
  } catch (err) {
    exportError = err;
    // A trap in the combined decode must not take the file details with it.
    try {
      doc = decode_inspect(bytes);
    } catch (inspectFailure) {
      inspectError = inspectFailure;
    }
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
  let unusableDropped = 0;
  if (decoded) {
    if (decoded.triangles.length > 0) {
      const drawn = dropUnusable(decoded.vertices, decoded.triangles, decoded.triColors || null);
      unusableDropped = drawn.dropped;
      buildMesh(drawn.vertices, drawn.indices, drawn.colors);
      setExport({
        mode: "part",
        name: file.name,
        vertices: decoded.vertices,
        triangles: decoded.triangles,
        triColors: decoded.triColors || null,
        bbox: summary && summary.bounding_box ? summary.bounding_box : null,
      });
    }
    buildCurves(decoded.curves);
  }
  setDisplayLabel(hasDisplay ? displayBlock.label : null);
  if (hasDisplay) {
    const drawn = dropUnusable(displayPoints, displaySegments || new Uint32Array(), null, 2);
    buildDisplayCarriers(drawn.vertices, drawn.indices);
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
    els.meta.innerHTML = `<div class="kv"><span>${escapeHtml(t("meta.inspectFailed"))}</span><code>${escapeHtml(
      inspectError.error_class || "unknown",
    )}</code></div><p class="dim"${enLangAttr()}>${escapeHtml(inspectError.detail || "")}</p>`;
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
    renderMassProperties(summary);
    renderQualityBadge(summary);
    refreshToggles(viewerState.curveCount);
  } else {
    clearGate();
    clearMassProperties();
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
        "(points and curves only, no 3D surface)",
    );
    setModelControlsEnabled(true);
    viewerState.status = "loaded";
    if (typeof activateSavedViewsForModel === "function") {
      activateSavedViewsForModel({ mode: "part", fileName: file.name, byteSize: file.size });
    }
  } else {
    setStatus(
      `${file.name} — ${summary.vertex_count} vertices, ` +
        `${summary.triangle_count} triangles` +
        (unusableDropped
          ? ` (${unusableDropped} with an unusable coordinate not drawn)`
          : ""),
    );
    setModelControlsEnabled(true);
    viewerState.status = "loaded";
    if (typeof activateSavedViewsForModel === "function") {
      activateSavedViewsForModel({ mode: "part", fileName: file.name, byteSize: file.size });
    }
  }
  if (typeof applySection === "function") applySection();
  publishState();
  resize();
}

/* ---- loading (Assembly Mode) ---- */

function finalizeAssemblyUI(doc, catalog, rootName, counts) {
  // Load into AssemblyUI (instance tree, badges, inspector, summary bar),
  // reflecting any per-part decode failures classified by AssemblyScene.
  const uiDoc = {
    ...doc,
    instances: doc.instances.map((rec) => {
      const inst = assemblyScene.instances.get(rec.instance_name);
      if (!inst) return rec;
      return {
        ...rec,
        placement_status: inst.userData.placementStatus || rec.placement_status,
        classification_detail: inst.userData.classificationDetail ?? rec.classification_detail,
      };
    }),
  };
  // setAssembly resets the tree's visibility and isolation; reset the scene too,
  // or an incremental merge keeps parts hidden that the tree shows as visible.
  assemblyScene.clearIsolation();
  assemblyUI.setAssembly(uiDoc, catalog);
  const candidates = typeof catalog.getProducts === "function" ? catalog.getProducts() : [];
  if (candidates.length > 1) {
    assemblyUI.setProductList(candidates, rootName);
  } else {
    assemblyUI.setProductList([]);
  }

  // Settle into the CATIA isometric view for the loaded product (the
  // autoFrame's plain fit already ran inside loadAssembly).
  frameAndSnapshotAssembly({ document: doc, catalog, counts, preset: "iso" });

  els.canvas.hidden = false;
  const missingPartNames =
    counts.unresolvedInstances > 0 && typeof catalog.listUnresolved === "function"
      ? catalog.listUnresolved(doc.instances || [])
      : [];
  const missingPartCount =
    counts.unresolvedInstances > 0
      ? (missingPartNames.length || counts.unresolvedInstances)
      : 0;
  updateDropCompactPrompt(missingPartCount);
  setAssemblyExport(rootName);
  const allUnresolved =
    counts.totalInstances > 0 &&
    counts.unresolvedInstances === counts.totalInstances &&
    counts.placedInstances === 0 &&
    counts.identityInstances === 0;
  const instanceSummary =
    `${rootName} — ${counts.totalInstances} instance${counts.totalInstances === 1 ? "" : "s"} ` +
    `(${counts.placedInstances} placed, ${counts.identityInstances} identity, ` +
    `${counts.unresolvedInstances} unresolved, ${counts.undecodableInstances} undecodable)`;
  setStatus(
    allUnresolved
      ? `${rootName} — ${counts.totalInstances} unresolved instance${counts.totalInstances === 1 ? "" : "s"}: ` +
          `a .CATProduct contains no 3D mesh; drop or browse missing .CATPart files (or a folder / .zip) to complete this assembly.`
      : counts.unresolvedInstances > 0
        ? `${instanceSummary}. Drop or browse missing .CATPart files to complete.`
        : instanceSummary,
  );
  setModelControlsEnabled(true);
  viewerState.status = "loaded";
  if (typeof activateSavedViewsForModel === "function") {
    const rootEntry =
      (catalog && typeof catalog.resolveProduct === "function" && catalog.resolveProduct(rootName)) ||
      (catalog && catalog.byPath && catalog.byPath.get(rootName)) ||
      null;
    const rootSize = rootEntry && Number.isFinite(rootEntry.size)
      ? rootEntry.size
      : rootEntry && rootEntry.file && Number.isFinite(rootEntry.file.size)
        ? rootEntry.file.size
        : null;
    activateSavedViewsForModel({ mode: "assembly", rootName, fileName: rootName, byteSize: rootSize });
  }
  if (typeof applySection === "function") applySection();
  publishState();
  resize();
}

function findMatchingCandidatePartNumbers(doc, incomingCatalog) {
  if (
    !doc ||
    !Array.isArray(doc.instances) ||
    !incomingCatalog ||
    typeof incomingCatalog.resolvePart !== "function"
  ) {
    return [];
  }
  const checked = new Set();
  const matched = [];
  for (const rec of doc.instances) {
    const pn = rec && rec.part_number ? String(rec.part_number).trim() : "";
    if (!pn) continue;
    const inst = assemblyScene.instances.get(rec.instance_name);
    const curStatus = inst?.userData?.placementStatus || rec.placement_status;
    if (curStatus !== "unresolved" && curStatus !== "undecodable") continue;
    const key = pn.toLowerCase();
    if (checked.has(key)) continue;
    checked.add(key);
    if (assemblyScene.geometryPool.has(pn)) continue;
    if (incomingCatalog.resolvePart(pn)) {
      matched.push(pn);
    }
  }
  return matched;
}

async function resolveAssemblyPartsIncrementally(doc, catalog, rootName, partNumbers, epoch) {
  clearError();
  viewerState.error = null;
  viewerState.status = "decoding";
  publishState();

  try {
    await ensureWasmReady();
  } catch (err) {
    if (isStaleLoad(epoch)) return false;
    throw { error_class: "viewer-init", detail: String(err) };
  }
  if (isStaleLoad(epoch)) return false;

  const counts = await assemblyScene.resolveIncrementalParts(doc, catalog, {
    partNumbers,
    decodeExport: decode_export,
    isCancelled: () => isStaleLoad(epoch),
    onProgress: ({ completed, total }) => {
      if (isStaleLoad(epoch)) return;
      const percent = total > 0 ? Math.floor((completed / total) * 100) : 100;
      setStatus(`Decoding assembly ${rootName}: ${completed}/${total} parts (${percent}%)…`);
    },
  });
  if (isStaleLoad(epoch) || !counts || counts.cancelled) return false;

  if (materialPreset !== "native") {
    applyMaterialPreset(materialPreset);
  }
  if (showEvenShading) {
    applyEvenShading(true);
  }

  finalizeAssemblyUI(doc, catalog, rootName, counts);
  return true;
}

async function loadAssemblyFromCatalog(catalog, preferredRoot = null, epoch = nextLoadEpoch(), { predecodedDoc = null } = {}) {
  activeCatalog = catalog;
  resetBeforeDecode("assembly");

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

  try {
    await ensureWasmReady();
  } catch (err) {
    if (isStaleLoad(epoch)) return;
    throw { error_class: "viewer-init", detail: String(err) };
  }
  if (isStaleLoad(epoch)) return;
  let doc = predecodedDoc;
  if (!doc) {
    const bytes = await rootProduct.getBytes();
    if (isStaleLoad(epoch)) return;
    doc = decode_product_structure(bytes);
  }

  // Load into AssemblyScene (instancing, GPU buffer pool, bounds)
  const counts = await assemblyScene.loadAssembly(doc, catalog, {
    decodeExport: decode_export,
    orbit,
    autoFrame: true,
    isCancelled: () => isStaleLoad(epoch),
    onProgress: ({ completed, total }) => {
      if (isStaleLoad(epoch)) return;
      const percent = total > 0 ? Math.floor((completed / total) * 100) : 100;
      setStatus(`Decoding assembly ${rootProduct.name}: ${completed}/${total} parts (${percent}%)…`);
    },
  });
  if (isStaleLoad(epoch) || !counts || counts.cancelled) return;

  finalizeAssemblyUI(doc, catalog, rootProduct.name, counts);
}

/* ---- Input Handling (Single Part vs Multi-File / Assembly) ---- */

async function loadS42MeshCollection(catalog, epoch = nextLoadEpoch()) {
  const manifest = buildS42FlatManifest(catalog);
  activeCatalog = catalog;
  resetBeforeDecode("assembly", manifest.title);
  els.assemblyPanel.hidden = true;
  els.inspectorPanel.hidden = true;
  els.explodedToolbar.hidden = true;
  els.canvas.hidden = false;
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

  try {
    await ensureWasmReady();
  } catch (err) {
    if (isStaleLoad(epoch)) return;
    throw { error_class: "viewer-init", detail: String(err) };
  }
  if (isStaleLoad(epoch)) return;
  const counts = await assemblyScene.loadAssembly(manifest, meshCatalog, {
    decodeExport: decode_export,
    orbit,
    autoFrame: false,
    isCancelled: () => isStaleLoad(epoch),
    onProgress: ({ completed, total }) => {
      if (isStaleLoad(epoch)) return;
      const percent = Math.floor((completed / total) * 100);
      setStatus(`Decoding S42 mesh view: ${completed}/${total} parts (${percent}%)…`);
      requestRender();
    },
  });
  if (isStaleLoad(epoch) || !counts || counts.cancelled) return;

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

  frameAndSnapshotAssembly({
    document: manifest,
    catalog,
    counts,
    preset: "iso",
    kind: "s42-unique-mesh-view",
  });
  els.assemblyViewNote.hidden = false;
  setAssemblyExport(manifest.title || "TR-1700-S42");
  setStatus(`TR-1700 S42 — ${counts.uniqueGeometries}/${S42_RENDERED_PART_COUNT} unique part meshes decoded`);
  setModelControlsEnabled(true);
  viewerState.status = "loaded";
  if (typeof activateSavedViewsForModel === "function") {
    activateSavedViewsForModel({
      mode: "assembly",
      rootName: manifest.title || "TR-1700-S42",
      fileName: manifest.title || "TR-1700-S42",
    });
  }
  if (typeof applySection === "function") applySection();
  publishState();
  resize();
}

let pendingAssemblyCatalog = null;
let mergeNextFileInput = false;

function formatZipWarnings(warnings) {
  if (!Array.isArray(warnings) || warnings.length === 0) return "";
  const byArchive = new Map();
  for (const w of warnings) {
    const archive = w.archive || "archive.zip";
    if (!byArchive.has(archive)) byArchive.set(archive, []);
    byArchive.get(archive).push(w.entry || w.path || "unknown");
  }
  const parts = [];
  for (const [archive, entries] of byArchive.entries()) {
    const shown = entries.length <= 5
      ? entries.join(", ")
      : `${entries.slice(0, 5).join(", ")} (+${entries.length - 5} more)`;
    parts.push(
      `Skipped ${entries.length} ${entries.length === 1 ? "entry" : "entries"} in ${archive} (unsupported compression): ${shown}.`,
    );
  }
  return parts.join(" ");
}

async function handleUploadedInputs(
  inputs,
  epoch = nextLoadEpoch(),
  { mergePending = false, allowMerge = true, ingested = null } = {},
) {
  clearIngestWarning();
  const existingCatalog = mergePending ? pendingAssemblyCatalog : null;
  if (!mergePending) {
    pendingAssemblyCatalog = null;
  }
  const canMergeIntoActiveAssembly = allowMerge && hasUnresolvedActiveAssembly();

  if (canMergeIntoActiveAssembly) {
    let incoming;
    let predecodedRootDoc = null;
    try {
      incoming = await ingestFiles(inputs);
      if (isStaleLoad(epoch)) return;
      if (!isS42Catalog(incoming.catalog) && incoming.hasRootProduct && incoming.rootProduct) {
        try {
          await ensureWasmReady();
        } catch (err) {
          if (isStaleLoad(epoch)) return;
          throw { error_class: "viewer-init", detail: String(err) };
        }
        if (isStaleLoad(epoch)) return;
        const rootBytes = await incoming.rootProduct.getBytes();
        if (isStaleLoad(epoch)) return;
        predecodedRootDoc = decode_product_structure(rootBytes);
      }
    } catch (err) {
      if (isStaleLoad(epoch)) return;
      const errorClass = (err && err.error_class) || "ingest-error";
      const detail = (err && err.detail) || String(err);
      viewerState.error = { error_class: errorClass, detail };
      showError(errorClass, detail);
      setStatus("Could not read the added file; open assembly unchanged.");
      publishState();
      return;
    }

    try {
      const zipWarning = formatZipWarnings(incoming.warnings);
      const activeRootName = viewerState.fileName;
      if (isS42Catalog(incoming.catalog)) {
        await loadS42MeshCollection(incoming.catalog, epoch);
      } else if (incoming.hasRootProduct && incoming.rootProduct) {
        await loadAssemblyFromCatalog(incoming.catalog, incoming.rootProduct.name, epoch, {
          predecodedDoc: predecodedRootDoc,
        });
      } else if (incoming.partsCount > 0) {
        const before = viewerState.assembly;
        const activeDoc = before && before.document;
        if (activeDoc && Array.isArray(activeDoc.instances)) {
          const matchedPartNumbers = findMatchingCandidatePartNumbers(activeDoc, incoming.catalog);
          if (matchedPartNumbers.length === 0) {
            // With no part missing there is nothing to protect: open what was added.
            if (Number(before.unresolvedInstances || 0) === 0) {
              // The browser empties a drop or a file list once the handler yields,
              // so what was already read is passed on.
              await handleUploadedInputs(inputs, epoch, { allowMerge: false, ingested: incoming });
              return;
            }
            showIngestWarning(
              [zipWarning, "The added files did not supply any missing part."]
                .filter(Boolean)
                .join(" "),
            );
            return;
          }
          for (const entry of incoming.catalog.getAllEntries()) {
            activeCatalog.register(entry);
          }
          const completed = await resolveAssemblyPartsIncrementally(
            activeDoc,
            activeCatalog,
            activeRootName,
            matchedPartNumbers,
            epoch,
          );
          if (!completed || isStaleLoad(epoch)) return;
        } else {
          for (const entry of incoming.catalog.getAllEntries()) {
            activeCatalog.register(entry);
          }
          if (isStaleLoad(epoch)) return;
          await loadAssemblyFromCatalog(activeCatalog, activeRootName, epoch);
          if (isStaleLoad(epoch)) return;
        }
        if (addedFilesChangedNothing(before, viewerState.assembly)) {
          showIngestWarning(
            [zipWarning, "The added files did not supply any missing part."]
              .filter(Boolean)
              .join(" "),
          );
          return;
        }
      } else {
        setStatus("No .CATPart files found in the selected input; open assembly unchanged.");
        publishState();
      }
      if (!isStaleLoad(epoch) && zipWarning) {
        showIngestWarning(zipWarning);
      }
      return;
    } catch (err) {
      if (isStaleLoad(epoch)) return;
      clearScene();
      activeCatalog = null;
      updateDropCompactPrompt(0);
      els.canvas.hidden = true;
      setUIMode("part");
      els.drop.classList.remove("compact");
      viewerState.status = "failed";
      viewerState.fileName = null;
      viewerState.error = {
        error_class: (err && err.error_class) || "ingest-error",
        detail: (err && err.detail) || String(err),
      };
      showError(viewerState.error.error_class, viewerState.error.detail);
      setStatus(
        viewerState.error.error_class === "viewer-init"
          ? "the viewer failed to initialise"
          : "Failed to load assembly",
      );
      publishState();
      return;
    }
  }
  let isSinglePart = false;
  if (!existingCatalog && !ingested) {
    if (inputs instanceof FileList || Array.isArray(inputs)) {
      if (inputs.length === 1) {
        const name = (inputs[0].name || "").toLowerCase();
        if (name.endsWith(".catpart") && !name.endsWith(".zip") && inputs[0] instanceof Blob) {
          isSinglePart = true;
        }
      }
    } else if (inputs && inputs.name && inputs instanceof Blob) {
      const name = inputs.name.toLowerCase();
      if (name.endsWith(".catpart") && !name.endsWith(".zip")) {
        isSinglePart = true;
      }
    }
  }

  if (isSinglePart) {
    const file = inputs[0] || inputs;
    await loadFile(file, epoch);
    return;
  }

  let result = null;
  const noticeParts = [];
  try {
    setStatus("Reading uploaded files…");
    const ingestOptions = {
      onProgress: ({ archive, completed, total }) => {
        if (isStaleLoad(epoch)) return;
        if (archive) {
          setStatus(`Unpacking ${archive}: ${completed}/${total} entries…`);
        } else {
          setStatus(`Unpacking: ${completed}/${total} entries…`);
        }
      },
    };
    if (existingCatalog) {
      ingestOptions.catalog = existingCatalog;
    }
    result = ingested || await ingestFiles(inputs, ingestOptions);
    if (isStaleLoad(epoch)) return;
    const zipWarning = formatZipWarnings(result.warnings);
    if (zipWarning) noticeParts.push(zipWarning);
    if (isS42Catalog(result.catalog)) {
      pendingAssemblyCatalog = null;
      await loadS42MeshCollection(result.catalog, epoch);
    } else if (result.hasRootProduct && result.rootProduct) {
      pendingAssemblyCatalog = null;
      await loadAssemblyFromCatalog(result.catalog, result.rootProduct.name, epoch);
    } else if (result.partsCount > 0 && result.productsCount === 0) {
      pendingAssemblyCatalog = null;
      const parts = result.catalog.getParts();
      if (parts.length > 1) {
        setPartBatch(result.catalog, parts, 0);
        await loadPartBatchEntry(0, epoch);
        if (isStaleLoad(epoch)) return;
      } else {
        clearPartBatch();
        const firstPart = parts[0];
        const bytes = await firstPart.getBytes();
        if (isStaleLoad(epoch)) return;
        const fakeFile = new File([bytes], firstPart.name);
        await loadFile(fakeFile, epoch);
        if (isStaleLoad(epoch)) return;
      }
    } else {
      pendingAssemblyCatalog = result.catalog;
      throw {
        error_class: "missing-product-file",
        detail: "No .CATProduct file found in uploaded files or archive",
      };
    }
    // A newer load may have started while this one was still finishing.
    if (isStaleLoad(epoch)) return;
    if (noticeParts.length > 0) {
      showIngestWarning(noticeParts.join(" "));
    }
  } catch (err) {
    if (isStaleLoad(epoch)) return;
    clearScene();
    activeCatalog = null;
    clearPartBatch();
    updateDropCompactPrompt(0);
    els.canvas.hidden = true;
    setUIMode("part");
    els.drop.classList.remove("compact");
    viewerState.status = "failed";
    viewerState.fileName = null;
    viewerState.inspect = null;
    viewerState.error = {
      error_class: (err && err.error_class) || "ingest-error",
      detail: (err && err.detail) || String(err),
    };
    if (/^missing-/.test(viewerState.error.error_class) && result && result.catalog) {
      pendingAssemblyCatalog = result.catalog;
    }
    showError(viewerState.error.error_class, viewerState.error.detail);
    setStatus(
      viewerState.error.error_class === "viewer-init"
        ? "the viewer failed to initialise"
        : "Failed to load assembly",
    );
    if (noticeParts.length > 0) {
      showIngestWarning(noticeParts.join(" "));
    }
    publishState();
  }
}

/* ---- Remote URL Loading ---- */

function clearModelHash() {
  if (!window.location?.hash || !window.history || typeof window.history.replaceState !== "function") return;
  const parsed = parseViewerHash(window.location.hash);
  if (parsed.models.length > 0) {
    const clean = window.location.href.split("#")[0];
    window.history.replaceState(null, "", clean);
  }
}

async function loadFromUrls(urls, { updateHash = true, preserveActiveScene = false } = {}, epoch = nextLoadEpoch()) {
  const hadActiveScene = Boolean(
    preserveActiveScene && (viewerState.status === "loaded" || hasActiveScene()),
  );
  if (viewerState.status === "loaded" && els.status) {
    lastLoadedStatusText = els.status.textContent || "";
  }
  const prevStatusText = lastLoadedStatusText || (els.status ? els.status.textContent : "");
  clearError();
  viewerState.status = "decoding";
  viewerState.error = null;
  publishState();
  setStatus(
    urls.length === 1
      ? "Fetching remote model…"
      : `Fetching ${urls.length} remote files…`,
  );

  let fetched;
  try {
    fetched = await fetchRemoteModels(urls, {
      onProgress: ({ index, total }) => {
        if (isStaleLoad(epoch)) return;
        if (total > 1) {
          setStatus(`Fetching remote file ${index}/${total}…`);
        }
      },
    });
  } catch (err) {
    if (isStaleLoad(epoch)) return false;
    const errorClass = (err && err.error_class) || "remote-cors-error";
    const detail = (err && err.detail) || String(err);
    if (hadActiveScene) {
      viewerState.status = "loaded";
      viewerState.error = null;
      if (prevStatusText) {
        setStatus(prevStatusText);
      }
      showRemoteFetchError(detail);
      publishState();
      return false;
    }
    clearScene();
    activeCatalog = null;
    clearPartBatch();
    updateDropCompactPrompt(0);
    els.canvas.hidden = true;
    setUIMode("part");
    els.drop.classList.remove("compact");
    viewerState.status = "failed";
    viewerState.fileName = null;
    viewerState.error = { error_class: errorClass, detail };
    showError(errorClass, detail);
    setStatus("Failed to load remote model");
    publishState();
    return false;
  }

  if (isStaleLoad(epoch)) return false;
  await handleUploadedInputs(fetched.files, epoch, { allowMerge: false });
  if (isStaleLoad(epoch)) return false;
  if (viewerState.status === "loaded") {
    shareSource = { models: fetched.urls };
    if (updateHash && window.history && typeof window.history.replaceState === "function") {
      const nextUrl = new URL(window.location.href.split("?")[0].split("#")[0]);
      nextUrl.hash = buildViewerHash({ models: fetched.urls });
      window.history.replaceState(null, "", nextUrl.toString());
    }
    return true;
  }
  return false;
}

/* ---- inputs listeners ---- */

els.input.addEventListener("change", () => {
  const mergePending = mergeNextFileInput;
  mergeNextFileInput = false;
  if (els.input.files && els.input.files.length > 0) {
    clearModelHash();
    handleUploadedInputs(els.input.files, nextLoadEpoch(), { mergePending });
  }
  els.input.value = "";
});

if (els.assemblyFolderInput) {
  els.assemblyFolderInput.addEventListener("change", () => {
    if (els.assemblyFolderInput.files && els.assemblyFolderInput.files.length > 0) {
      handleUploadedInputs(els.assemblyFolderInput.files);
    }
    els.assemblyFolderInput.value = "";
  });
}

els.s42FolderButton.addEventListener("click", () => els.s42FolderInput.click());
els.s42FolderInput.addEventListener("change", () => {
  if (els.s42FolderInput.files && els.s42FolderInput.files.length > 0) {
    clearModelHash();
    handleUploadedInputs(els.s42FolderInput.files);
  }
  els.s42FolderInput.value = "";
});

els.drop.addEventListener("click", () => {
  mergeNextFileInput = false;
  els.input.click();
});
if (els.drop.tagName !== "BUTTON") {
  els.drop.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" || ev.key === " " || ev.key === "Spacebar") {
      if (ev.key === " " || ev.key === "Spacebar") ev.preventDefault();
      mergeNextFileInput = false;
      els.input.click();
    }
  });
}
if (els.errorTryAnother) {
  els.errorTryAnother.addEventListener("click", () => {
    mergeNextFileInput = false;
    els.input.click();
  });
}
if (els.errorAddMissing) {
  els.errorAddMissing.addEventListener("click", () => {
    mergeNextFileInput = true;
    els.input.click();
  });
}
if (els.errorLoadSample) {
  els.errorLoadSample.addEventListener("click", () => {
    mergeNextFileInput = false;
    loadSample("box.sample");
  });
}
function preventWindowDropDefaults(target = window) {
  if (!target || typeof target.addEventListener !== "function") {
    return () => {};
  }
  const prevent = (ev) => ev.preventDefault();
  target.addEventListener("dragover", prevent, false);
  target.addEventListener("drop", prevent, false);
  return () => {
    target.removeEventListener("dragover", prevent, false);
    target.removeEventListener("drop", prevent, false);
  };
}
preventWindowDropDefaults(window);

function isFileDragEvent(ev) {
  const dt = ev && ev.dataTransfer;
  if (!dt) return false;
  if (dt.types) {
    return Array.prototype.includes.call(dt.types, "Files");
  }
  return !!(dt.files && dt.files.length > 0);
}

let stageDragDepth = 0;

function setStageDragActive(active) {
  if (els.drop) {
    els.drop.classList.toggle("over", active);
  }
  if (els.stageDropOverlay) {
    if (active) updateStageDropOverlayCopy();
    els.stageDropOverlay.hidden = !active;
  }
}

function resetStageDragState() {
  stageDragDepth = 0;
  setStageDragActive(false);
}

const stageDropTarget = els.stage || els.drop;
if (stageDropTarget) {
  stageDropTarget.addEventListener("dragenter", (ev) => {
    if (!isFileDragEvent(ev)) return;
    ev.preventDefault();
    stageDragDepth += 1;
    if (stageDragDepth === 1) {
      setStageDragActive(true);
    }
  });
  stageDropTarget.addEventListener("dragover", (ev) => {
    if (!isFileDragEvent(ev)) return;
    ev.preventDefault();
    if (ev.dataTransfer) {
      try {
        ev.dataTransfer.dropEffect = "copy";
      } catch {
        // Ignore read-only dataTransfer in synthetic events.
      }
    }
    if (stageDragDepth === 0) {
      stageDragDepth = 1;
      setStageDragActive(true);
    }
  });
  stageDropTarget.addEventListener("dragleave", () => {
    if (stageDragDepth === 0) return;
    stageDragDepth = Math.max(0, stageDragDepth - 1);
    if (stageDragDepth === 0) {
      setStageDragActive(false);
    }
  });
  stageDropTarget.addEventListener("drop", (ev) => {
    const hasFiles = isFileDragEvent(ev);
    resetStageDragState();
    if (!hasFiles) return;
    ev.preventDefault();
    if (ev.dataTransfer) {
      clearModelHash();
      handleUploadedInputs(ev.dataTransfer);
    }
  });
}
window.addEventListener("dragend", resetStageDragState);
window.addEventListener("blur", resetStageDragState);
window.addEventListener("drop", resetStageDragState);

els.curvesBtn.addEventListener("click", () => {
  showCurves = !showCurves;
  if (curveGroup) curveGroup.visible = showCurves;
  assemblyScene.setCurvesVisible(showCurves);
  refreshToggles(viewerState.curveCount);
  requestRender();
  publishState();
});

function applyPartHlrMaterial() {
  if (!meshObject) return;
  const targetMat = showHiddenLine ? hlrMaterial : solidMaterial;
  if (!targetMat) return;
  meshObject.traverse((child) => {
    if (child.isMesh) {
      child.material = targetMat;
      child.renderOrder = 0;
    }
  });
}

function setHiddenLineMode(enabled, { persist = true } = {}) {
  if (enabled && displaySettings.xrayEnabled) setXrayState(false);
  showHiddenLine = !!enabled;
  if (showHiddenLine && showWireframe) {
    showWireframe = false;
    if (solidMaterial) solidMaterial.wireframe = false;
    assemblyScene.setWireframe(false);
  }
  displaySettings = {
    ...displaySettings,
    renderMode: showHiddenLine ? RENDER_MODES.hlr : RENDER_MODES.shaded,
  };
  if (persist) {
    saveDisplaySettings(safeLocalStorage(), displaySettings);
  }
  applyPartHlrMaterial();
  refreshEdgesVisibility();
  assemblyScene.setHiddenLineRemoved(showHiddenLine);
  applyEdgeColor();
  refreshToggles(viewerState.curveCount);
  requestRender();
  publishState();
}

els.wireBtn.addEventListener("click", () => {
  showWireframe = !showWireframe;
  if (showWireframe && showHiddenLine) {
    setHiddenLineMode(false);
  }
  if (solidMaterial) solidMaterial.wireframe = showWireframe;
  if (bodySelectionMaterial) bodySelectionMaterial.wireframe = showWireframe;
  assemblyScene.setWireframe(showWireframe);
  refreshToggles(viewerState.curveCount);
  requestRender();
  publishState();
});

if (els.xrayBtn) {
  els.xrayBtn.addEventListener("click", () => {
    setXrayState(!displaySettings.xrayEnabled);
  });
}

if (els.hlrBtn) {
  els.hlrBtn.addEventListener("click", () => {
    setHiddenLineMode(!showHiddenLine);
  });
}

els.edgesBtn.addEventListener("click", () => {
  showEdges = !showEdges;
  refreshEdgesVisibility();
  assemblyScene.setEdges(showEdges);
  refreshToggles(viewerState.curveCount);
  requestRender();
  publishState();
});

els.shadingBtn.addEventListener("click", () => {
  applyEvenShading(!showEvenShading);
  els.shadingBtn.setAttribute("aria-pressed", showEvenShading ? "true" : "false");
  refreshToggles(viewerState.curveCount);
  publishState();
});

function setDisplayUnit(nextUnit) {
  const normalized = normalizeUnit(nextUnit);
  displayUnit = normalized;
  if (els.massUnitToggle) {
    for (const b of els.massUnitToggle.querySelectorAll("button[data-unit]")) {
      const active = b.getAttribute("data-unit") === displayUnit;
      b.classList.toggle("active", active);
      b.setAttribute("aria-pressed", active ? "true" : "false");
    }
  }
  if (measureUnitsGroup) {
    measureUnitsGroup.querySelectorAll("button[data-unit]").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.unit === displayUnit));
    });
  }
  if (currentMassSummary) {
    renderMassProperties(currentMassSummary);
  }
  if (assemblyUI && typeof assemblyUI.setMassUnit === "function") {
    assemblyUI.setMassUnit(displayUnit);
  }
  for (const entry of measureEntries) {
    rebuildEntryOverlay(entry);
  }
  updateSizeReadout();
  syncBoundingBoxOverlay();
  renderBodiesPanel();
  renderMeasureList();
  if (measuring && activeMeasureId !== null && pendingPicks.length === 0) {
    const active = measureEntries.find((e) => e.id === activeMeasureId);
    if (active) setMeasureStatus(formatMeasurementRow(active, displayUnit), false);
  }
  if (typeof setSectionUnit === "function") {
    setSectionUnit(displayUnit);
  } else {
    publishState();
  }
}

if (els.massUnitToggle) {
  els.massUnitToggle.addEventListener("click", (ev) => {
    const btn = ev.target && ev.target.closest ? ev.target.closest("button[data-unit]") : null;
    if (!btn) return;
    const nextUnit = btn.getAttribute("data-unit");
    if (!nextUnit || nextUnit === displayUnit) return;
    setDisplayUnit(nextUnit);
  });
}

if (els.massMaterial) {
  els.massMaterial.addEventListener("change", () => {
    massMaterialId = els.massMaterial.value;
    const preset = getMaterialPreset(massMaterialId);
    if (preset && typeof preset.densityGcm3 === "number") {
      setMassDensityInvalid(false);
      massDensityGcm3 = preset.densityGcm3;
      if (els.massDensity) els.massDensity.value = preset.densityGcm3.toFixed(2);
    }
    if (currentMassSummary) {
      renderMassProperties(currentMassSummary);
      publishState();
    }
  });
}

if (els.massDensity) {
  els.massDensity.addEventListener("input", () => {
    const raw = String(els.massDensity.value || "").trim();
    const parsed = Number.parseFloat(raw);
    if (raw !== "" && Number.isFinite(parsed) && parsed > 0) {
      setMassDensityInvalid(false);
      massDensityGcm3 = parsed;
      massMaterialId = "custom";
      if (els.massMaterial) els.massMaterial.value = "custom";
    } else {
      setMassDensityInvalid(true);
      massDensityGcm3 = null;
    }
    if (currentMassSummary) {
      renderMassProperties(currentMassSummary);
      publishState();
    }
  });
}

if (els.cogToggle) {
  els.cogToggle.addEventListener("click", () => {
    if (els.cogToggle.disabled) return;
    showCogMarker = !showCogMarker;
    if (currentMassSummary) {
      renderMassProperties(currentMassSummary);
      publishState();
    }
  });
}

if (els.massCopyJson) {
  const defaultMassCopyLabel =
    els.massCopyJson.textContent ||
    (isSpanish() ? "Copiar JSON" : "Copy JSON");
  let massCopyResetTimer = 0;

  const setMassCopyFeedback = (buttonLabel, statusMessage) => {
    els.massCopyJson.textContent = buttonLabel;
    if (typeof window !== "undefined" && window.CARDIS && typeof window.CARDIS.announceStatus === "function") {
      window.CARDIS.announceStatus(statusMessage);
    }
    if (massCopyResetTimer) {
      clearTimeout(massCopyResetTimer);
      massCopyResetTimer = 0;
    }
    massCopyResetTimer = setTimeout(() => {
      massCopyResetTimer = 0;
      if (els.massCopyJson) els.massCopyJson.textContent = defaultMassCopyLabel;
    }, 1500);
  };

  els.massCopyJson.addEventListener("click", async () => {
    if (!currentMassSummary) return;
    const isEs = isSpanish();
    const snapshot = buildMassPropertiesSnapshot({
      fileName: viewerState.fileName,
      bbox: currentMassSummary.bounding_box || null,
      massProperties: currentMassSummary.mass_properties || null,
      unit: displayUnit,
      materialId: massMaterialId,
      densityGcm3: massDensityValid ? massDensityGcm3 : null,
    });
    const text = JSON.stringify(snapshot, null, 2);
    try {
      if (!navigator.clipboard || typeof navigator.clipboard.writeText !== "function") {
        throw new Error("Clipboard API unavailable");
      }
      await navigator.clipboard.writeText(text);
      setMassCopyFeedback(
        isEs ? "Copiado" : "Copied",
        isEs ? "JSON de propiedades de masa copiado al portapapeles." : "Mass properties JSON copied to clipboard.",
      );
    } catch {
      // Fallback: no clipboard permission in headless/insecure context
      setMassCopyFeedback(
        isEs ? "No se pudo copiar" : "Copy failed",
        isEs ? "No se pudo copiar el JSON de propiedades de masa." : "Failed to copy mass properties JSON.",
      );
    }
  });
}

els.materialBtn.addEventListener("click", () => {
  applyMaterialPreset(materialPreset === "native" ? "cad-gray" : "native");
  els.materialBtn.setAttribute("aria-pressed", materialPreset === "native" ? "true" : "false");
});

for (const name of VIEW_NAMES) {
  const btn = els.viewButtons[name];
  if (!btn) continue;
  btn.addEventListener("click", () => {
    orbit.setPreset(name, currentFit(), () => publishState());
    publishState();
  });
}

if (els.projectionBtn) {
  els.projectionBtn.addEventListener("click", () => {
    setProjection(projectionMode === "orthographic" ? "perspective" : "orthographic");
  });
}

if (els.upZBtn) {
  els.upZBtn.addEventListener("click", () => {
    orbit.setUpAxis("+z");
    orientationGizmo.setUpAxis("+z");
    saveUpAxisPref("+z");
    refreshReferenceGrid();
    syncOrientationControls();
    requestRender();
    publishState();
  });
}

if (els.upYBtn) {
  els.upYBtn.addEventListener("click", () => {
    orbit.setUpAxis("+y");
    orientationGizmo.setUpAxis("+y");
    saveUpAxisPref("+y");
    refreshReferenceGrid();
    syncOrientationControls();
    requestRender();
    publishState();
  });
}

if (els.upFlipBtn) {
  els.upFlipBtn.addEventListener("click", () => {
    orbit.flipUpAxis();
    const nextUp = orbit.readout().upAxis;
    orientationGizmo.setUpAxis(nextUp);
    saveUpAxisPref(nextUp);
    refreshReferenceGrid();
    syncOrientationControls();
    requestRender();
    publishState();
  });
}

if (els.orbitModeBtn) {
  els.orbitModeBtn.addEventListener("click", () => {
    const nextMode = orbit.readout().orbitMode === "free" ? "fixed" : "free";
    orbit.setOrbitMode(nextMode);
    saveOrbitModePref(nextMode);
    syncOrientationControls();
    requestRender();
    publishState();
  });
}

if (els.axesBtn) {
  els.axesBtn.addEventListener("click", () => {
    showOriginAxes = !showOriginAxes;
    els.axesBtn.setAttribute("aria-pressed", showOriginAxes ? "true" : "false");
    if (originAxesGroup) originAxesGroup.visible = showOriginAxes;
    requestRender();
    publishState();
  });
}

if (els.gridBtn) {
  els.gridBtn.setAttribute("aria-pressed", showReferenceGrid ? "true" : "false");
  els.gridBtn.addEventListener("click", () => {
    showReferenceGrid = !showReferenceGrid;
    displaySettings = { ...displaySettings, showGrid: showReferenceGrid };
    saveDisplaySettings(safeLocalStorage(), displaySettings);
    els.gridBtn.setAttribute("aria-pressed", showReferenceGrid ? "true" : "false");
    if (referenceGridGroup) referenceGridGroup.visible = showReferenceGrid;
    requestRender();
    publishState();
  });
}

if (els.bboxBtn) {
  els.bboxBtn.addEventListener("click", () => {
    if (els.bboxBtn.disabled) return;
    showBoundingBox = !showBoundingBox;
    syncBoundingBoxOverlay();
    publishState();
  });
}

if (els.gizmoOverlay) {
  const gizmoNdc = (ev) => {
    const rect = els.gizmoOverlay.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    return {
      x: ((ev.clientX - rect.left) / rect.width) * 2 - 1,
      y: -((ev.clientY - rect.top) / rect.height) * 2 + 1,
    };
  };
  els.gizmoOverlay.addEventListener("pointerdown", (ev) => {
    ev.stopPropagation();
  });
  els.gizmoOverlay.addEventListener("pointermove", (ev) => {
    const ndc = gizmoNdc(ev);
    if (!ndc) return;
    orientationGizmo.syncFromCamera(camera);
    const face = orientationGizmo.hitTestFace(ndc.x, ndc.y);
    els.gizmoOverlay.style.cursor = face ? "pointer" : "default";
    if (orientationGizmo.setHoverFace(face)) requestRender();
  });
  els.gizmoOverlay.addEventListener("pointerleave", () => {
    els.gizmoOverlay.style.cursor = "default";
    if (orientationGizmo.setHoverFace(null)) requestRender();
  });
  els.gizmoOverlay.addEventListener("click", (ev) => {
    ev.stopPropagation();
    if (ev.target && typeof ev.target.closest === "function" && ev.target.closest("button[data-gizmo-face]")) {
      return;
    }
    const ndc = gizmoNdc(ev);
    if (!ndc) return;
    orientationGizmo.syncFromCamera(camera);
    const face = orientationGizmo.hitTestFace(ndc.x, ndc.y);
    if (!face) return;
    orbit.setPreset(face, currentFit(), () => publishState());
    publishState();
  });
  bindGizmoFaceControls(els.gizmoOverlay, {
    gizmo: orientationGizmo,
    onRender: () => requestRender(),
    onSelectFace: (face) => {
      orbit.setPreset(face, currentFit(), () => publishState());
      publishState();
    },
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
    setBodyVisibility(k, !comp.visible);
    return;
  }
  const isoBtn = ev.target.closest("button.body-isolate");
  if (isoBtn) {
    const k = Number(isoBtn.dataset.body);
    if (Number.isInteger(k)) isolateBody(k);
    return;
  }
  const fitBtn = ev.target.closest("button.body-fit");
  if (fitBtn) {
    const k = Number(fitBtn.dataset.body);
    if (Number.isInteger(k)) {
      selectBody(k, { frame: true, scroll: false });
    }
    return;
  }
  const showAll = ev.target.closest("button.bodies-show-all");
  if (showAll) {
    showAllBodies({ focusFirst: true });
    return;
  }
  const row = ev.target.closest(".body-row");
  if (row) {
    const k = Number(row.dataset.body);
    if (Number.isInteger(k)) {
      selectBody(k, { frame: true, scroll: false });
    }
  }
});

/* ---- boot: the wasm module initialises on demand before the first decode ---- */

// Sample parts: small synthetic files from tests/fixtures_gen.py, for a
// visitor with no CATIA file at hand. Same path as a dropped file.
// Stored as .sample so no .CATPart file sits in the repository (the
// corpus rule); the viewer gets it under its CATIA name.
async function loadSample(file) {
  const epoch = nextLoadEpoch();
  const url = new URL(`samples/${file}`, import.meta.url);
  try {
    const response = await fetch(url);
    if (isStaleLoad(epoch)) return;
    if (!response.ok) {
      const detail = `Could not fetch sample "${file}" (HTTP ${response.status}${response.statusText ? ` ${response.statusText}` : ""}).`;
      clearScene();
      clearPartBatch();
      viewerState.status = "failed";
      viewerState.fileName = file;
      viewerState.error = { error_class: "sample-fetch-error", detail };
      showError("sample-fetch-error", detail);
      setStatus(`sample fetch failed: HTTP ${response.status}`);
      publishState();
      return;
    }
    const buf = await response.arrayBuffer();
    if (isStaleLoad(epoch)) return;
    const name = file.replace(/\.sample$/, ".CATPart");
    await handleUploadedInputs([new File([buf], name)], epoch, { allowMerge: false });
    if (isStaleLoad(epoch)) return;
    if (viewerState.status === "loaded") shareSource = { sample: file };
  } catch (err) {
    if (isStaleLoad(epoch)) return;
    const detail = `Could not fetch sample "${file}": ${err && err.message ? err.message : String(err)}`;
    clearScene();
    clearPartBatch();
    viewerState.status = "failed";
    viewerState.fileName = file;
    viewerState.error = { error_class: "sample-fetch-error", detail };
    showError("sample-fetch-error", detail);
    setStatus(`sample fetch failed: ${err && err.message ? err.message : String(err)}`);
    publishState();
  }
}

els.s42FolderButton.disabled = false;
if (els.errorLoadSample) {
  els.errorLoadSample.disabled = false;
}
document.querySelectorAll("button[data-sample]").forEach((btn) => {
  btn.disabled = false;
  btn.addEventListener("click", () => loadSample(btn.dataset.sample.replace(/^samples\//, "")));
});
setStatus("Drop a .CATPart, .CATProduct, or .zip — runs fully in your browser.");
resize();

(async () => {
  const hashState = parseViewerHash(window.location?.hash || "");
  if (hashState.models.length > 0) {
    await loadFromUrls(hashState.models, { updateHash: false });
    applySharedView();
    return;
  }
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
    viewerState.inspect = null;
    viewerState.error = { error_class: "flat-assembly-error", detail: String(err) };
    showError(viewerState.error.error_class, viewerState.error.detail);
    setStatus("Failed to load flat assembly");
    publishState();
  }
  // ?sample=box.sample (the gallery's "Open this file in the viewer").
  const askedSample = new URLSearchParams(location.search).get("sample");
  if (askedSample && /^[a-z0-9-]+\.sample$/.test(askedSample)) await loadSample(askedSample);
  // Files dropped on the home page arrive through this browser's own storage
  // (../handoff.js): nothing is uploaded, and they are deleted as they are read.
  if (new URLSearchParams(location.search).has("from-home") && window.CardisHandoff) {
    const rawHandoff = await window.CardisHandoff.take();
    if (window.history && typeof window.history.replaceState === "function") {
      const nextUrl = new URL(location.href);
      nextUrl.searchParams.delete("from-home");
      window.history.replaceState(null, "", nextUrl.pathname + nextUrl.search + nextUrl.hash);
    }
    const handoff = Array.isArray(rawHandoff)
      ? { status: rawHandoff.length > 0 ? "ok" : "empty", files: rawHandoff }
      : (rawHandoff && typeof rawHandoff === "object" ? rawHandoff : { status: "empty", files: [] });
    if (handoff.status === "ok" && Array.isArray(handoff.files) && handoff.files.length > 0) {
      await handleUploadedInputs(handoff.files);
    } else if (handoff.status === "expired") {
      const msg = "The file dropped on the home page expired before it could open. Drop the file here again.";
      setStatus(msg);
      showIngestWarning(msg);
    } else if (handoff.status === "blocked") {
      const msg = "Browser storage blocked passing the file from the home page. Drop the file here directly.";
      setStatus(msg);
      showIngestWarning(msg);
    } else {
      const msg = "No pending file was found from the home page. Drop the file here again.";
      setStatus(msg);
      showIngestWarning(msg);
    }
  }
  applySharedView();
})().catch((err) => {
  setStatus("the viewer failed to initialise");
  showError("viewer-init", String(err));
  viewerState.status = "failed";
  publishState();
});

window.addEventListener("hashchange", async () => {
  const hashState = parseViewerHash(window.location?.hash || "");
  if (hashState.models.length > 0) {
    const current = shareSource?.models || [];
    const sameModels =
      current.length === hashState.models.length &&
      current.every((u, idx) => u === hashState.models[idx]);
    if (!sameModels) {
      await loadFromUrls(hashState.models, { updateHash: false });
    }
  }
  applySharedView();
});
resize();
publishState();

// Foldable side panels: wire disclosure buttons and start folded on small screens.
const startFolded = Boolean(window.matchMedia && window.matchMedia("(max-width: 900px)").matches);
document.querySelectorAll(".fold-toggle").forEach((btn) => {
  const bodyId = btn.getAttribute("aria-controls");
  const body = bodyId ? document.getElementById(bodyId) : null;
  if (!body) return;
  if (startFolded) {
    btn.setAttribute("aria-expanded", "false");
    body.hidden = true;
  }
  btn.addEventListener("click", () => {
    const expanded = btn.getAttribute("aria-expanded") === "true";
    btn.setAttribute("aria-expanded", String(!expanded));
    body.hidden = expanded;
  });
});

/* ---- Viewer tools (2026-12-21): find a part, tap to pick, section cut,
   save image, full screen, keyboard. Each is camera, clipping or DOM work
   only: none changes what was decoded. ---- */

// 3D left-click picking (Part Mode & Assembly Mode) + short right-click viewport context menu.
{
  const raycaster = new THREE.Raycaster();
  let leftDown = null;
  let rightDown = null;

  function isEffectivelyVisible(obj) {
    for (let cur = obj; cur; cur = cur.parent) {
      if (cur.visible === false) return false;
    }
    return true;
  }

  function pickSceneTarget(clientX, clientY) {
    const rect = els.canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const ndc = new THREE.Vector2(
      ((clientX - rect.left) / rect.width) * 2 - 1,
      -((clientY - rect.top) / rect.height) * 2 + 1,
    );
    raycaster.setFromCamera(ndc, camera);
    if (camera.isOrthographicCamera) {
      raycaster.ray.origin.set(ndc.x, ndc.y, -1).unproject(camera);
    }
    if (viewerState.mode === "assembly" && assemblyScene.root) {
      const hit = firstVisibleHit(
        raycaster
          .intersectObject(assemblyScene.root, true)
          .filter((h) => /__mesh$/.test(h.object.name || "") && isEffectivelyVisible(h.object)),
        renderer.clippingPlanes,
      );
      if (!hit) return null;
      return {
        kind: "assembly-instance",
        instanceId: hit.object.name.replace(/__mesh$/, ""),
        hit,
      };
    }

    if (viewerState.mode === "part" && meshObject) {
      const targets = bodiesComponents
        ? bodiesComponents.filter((c) => c.visible && c.mesh).map((c) => c.mesh)
        : meshObject.children.filter((c) => c.isMesh && c.visible);
      if (!targets.length) return null;
      const hit = firstVisibleHit(
        raycaster.intersectObjects(targets, false),
        renderer.clippingPlanes,
      );
      if (!hit) return null;
      if (bodiesComponents) {
        const match = /^body-(\d+)$/.exec(hit.object.name || "");
        const bodyIndex = match
          ? Number(match[1])
          : bodiesComponents.findIndex((c) => c.mesh === hit.object);
        if (bodyIndex >= 0 && bodyIndex < bodiesComponents.length) {
          return { kind: "part-body", bodyIndex, hit };
        }
        return null;
      }
      return { kind: "part-surface", bodyIndex: 0, hit };
    }

    return null;
  }

  const sceneWrapEl = document.getElementById("scene-wrap") || els.canvas.parentElement;
  viewportContextMenu = createViewportContextMenu({
    container: sceneWrapEl,
    document: window.document,
    returnFocusTo: els.canvas,
    onAction: (actionId, ctx) => {
      if (viewerState.mode === "assembly") {
        const targetId = ctx && ctx.kind === "assembly-instance" ? ctx.instanceId : null;
        if (actionId === "hide" && targetId) {
          if (assemblyUI.getIsolatedInstance() === targetId) {
            assemblyUI.isolatedInstanceId = null;
            assemblyScene.isolatedInstanceId = null;
          }
          assemblyUI.setInstanceVisibility(targetId, false);
          if (assemblyUI.getSelectedInstance() && assemblyUI.getSelectedInstance().instance_name === targetId) {
            assemblyUI.clearSelection();
          }
          requestRender();
          publishState();
        } else if (actionId === "isolate" && targetId) {
          assemblyUI.isolateInstance(targetId);
        } else if (actionId === "fit") {
          if (targetId) {
            assemblyScene.frameInstance(targetId, orbit);
            requestRender();
            publishState();
          } else {
            fitToWindow();
          }
        } else if (actionId === "show-all") {
          assemblyUI.showAllInstances();
        }
        return;
      }

      if (viewerState.mode === "part") {
        const bodyIndex = ctx && (ctx.kind === "part-body" || ctx.kind === "part-surface")
          ? ctx.bodyIndex
          : null;
        if (actionId === "hide" && bodyIndex !== null) {
          setBodyVisibility(bodyIndex, false);
        } else if (actionId === "isolate" && bodyIndex !== null) {
          isolateBody(bodyIndex);
        } else if (actionId === "fit") {
          if (bodyIndex !== null) {
            frameBody(bodyIndex);
          } else {
            fitToWindow();
          }
        } else if (actionId === "show-all") {
          showAllBodies();
        }
      }
    },
  });

  els.canvas.addEventListener("pointerdown", (ev) => {
    // A second finger makes the gesture a pinch or pan, never a tap.
    if (ev.isPrimary === false) {
      leftDown = null;
      rightDown = null;
      return;
    }
    if (ev.button === 0 && !ev.shiftKey && !(ev.buttons & 4)) {
      leftDown = { x: ev.clientX, y: ev.clientY, t: performance.now(), id: ev.pointerId };
      rightDown = null;
      return;
    }
    if (ev.button === 2) {
      rightDown = { x: ev.clientX, y: ev.clientY, t: performance.now(), id: ev.pointerId };
      leftDown = null;
      return;
    }
    leftDown = null;
    rightDown = null;
  });

  els.canvas.addEventListener("pointerup", (ev) => {
    if (ev.button === 0) {
      const d = leftDown;
      leftDown = null;
      if (measuring) return;
      if (ev.shiftKey) return;
      if (!d || d.id !== ev.pointerId) return;
      if (Math.hypot(ev.clientX - d.x, ev.clientY - d.y) > 6 || performance.now() - d.t > 500) return;
      if (viewportContextMenu && viewportContextMenu.isOpen()) {
        viewportContextMenu.close();
      }
      if (viewerState.status !== "loaded") return;

      const picked = pickSceneTarget(ev.clientX, ev.clientY);
      if (!picked) {
        if (viewerState.mode === "assembly") {
          assemblyUI.clearSelection();
        } else if (viewerState.mode === "part") {
          selectBody(null);
        }
        return;
      }

      if (picked.kind === "assembly-instance") {
        assemblyUI.selectInstance(picked.instanceId);
        const row = assemblyUI.getSelectedNodeElement && assemblyUI.getSelectedNodeElement();
        if (row && !row.hidden && row.scrollIntoView) row.scrollIntoView({ block: "nearest" });
      } else if (picked.kind === "part-body" || picked.kind === "part-surface") {
        selectBody(picked.bodyIndex, { frame: false, scroll: true });
      }
      return;
    }

    if (ev.button === 2) {
      const d = rightDown;
      rightDown = null;
      if (measuring) return;
      if (viewerState.status !== "loaded") return;
      const up = { x: ev.clientX, y: ev.clientY, t: performance.now(), id: ev.pointerId };
      if (!isShortRightClick(d, up)) return;

      const picked = pickSceneTarget(ev.clientX, ev.clientY);
      let isIsolated = false;
      if (picked) {
        if (picked.kind === "assembly-instance") {
          assemblyUI.selectInstance(picked.instanceId, { frame: false });
          const row = assemblyUI.getSelectedNodeElement && assemblyUI.getSelectedNodeElement();
          if (row && !row.hidden && row.scrollIntoView) row.scrollIntoView({ block: "nearest" });
          isIsolated = assemblyUI.getIsolatedInstance() === picked.instanceId;
        } else if (picked.kind === "part-body" || picked.kind === "part-surface") {
          selectBody(picked.bodyIndex, { frame: false, scroll: true });
          isIsolated = isolatedBodyIndex === picked.bodyIndex;
        }
      }

      if (viewportContextMenu) {
        viewportContextMenu.open({
          clientX: ev.clientX,
          clientY: ev.clientY,
          hasTarget: Boolean(picked),
          isIsolated,
          context: picked,
        });
      }
    }
  });
}

// Section cut: independent flippable X, Y, and Z clipping planes with visual plane helpers.
const sectionBtn = document.getElementById("section-toggle");
const sectionPanel = document.getElementById("section-panel");
const sectionShowPlanes = document.getElementById("section-show-planes");
const sectionResetBtn = document.getElementById("section-reset");
const sectionUnitReadout = document.getElementById("section-unit-readout");
const sectionEmptyNotice = document.getElementById("section-empty-notice");
const sectionEnableXBtn = document.getElementById("section-enable-x-btn");
const sectionControls = Object.fromEntries(
  SECTION_AXES.map((axis) => [
    axis,
    {
      row: sectionPanel ? sectionPanel.querySelector(`.section-row[data-axis="${axis}"]`) : null,
      enable: document.getElementById(`section-enable-${axis}`),
      flip: document.getElementById(`section-flip-${axis}`),
      slider: document.getElementById(`section-slider-${axis}`),
      offset: document.getElementById(`section-offset-${axis}`),
      unit: document.getElementById(`section-unit-${axis}`),
    },
  ]),
);
var sectionState = createSectionState();
var sectionUnit = "mm";
const SECTION_PLANE_COLORS = { x: 0xe06c44, y: 0x4ea86d, z: 0x4ca3b8 };
var sectionHelperGroup = new THREE.Group();
sectionHelperGroup.name = "SectionPlaneHelpers";
sectionHelperGroup.visible = false;
scene.add(sectionHelperGroup);

const sectionHelpers = Object.fromEntries(
  SECTION_AXES.map((axis) => {
    const color = SECTION_PLANE_COLORS[axis];
    const holder = new THREE.Group();
    const quad = new THREE.Mesh(
      new THREE.PlaneGeometry(1, 1),
      new THREE.MeshBasicMaterial({
        color,
        transparent: true,
        opacity: 0.09,
        side: THREE.DoubleSide,
        depthWrite: false,
      }),
    );
    const borderGeom = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(-0.5, -0.5, 0),
      new THREE.Vector3(0.5, -0.5, 0),
      new THREE.Vector3(0.5, 0.5, 0),
      new THREE.Vector3(-0.5, 0.5, 0),
    ]);
    const border = new THREE.LineLoop(
      borderGeom,
      new THREE.LineBasicMaterial({
        color,
        transparent: true,
        opacity: 0.65,
        depthWrite: false,
      }),
    );
    holder.add(quad, border);
    if (axis === "x") holder.rotation.y = Math.PI / 2;
    else if (axis === "y") holder.rotation.x = Math.PI / 2;
    holder.visible = false;
    sectionHelperGroup.add(holder);
    return [axis, holder];
  }),
);

function syncSectionUI(fit, skipOffsetAxis = null) {
  const unit = normalizeUnit(sectionUnit);
  const isEs = document.documentElement?.lang === "es";
  if (sectionBtn) {
    sectionBtn.setAttribute("aria-pressed", String(sectionState.open));
    sectionBtn.setAttribute("aria-expanded", String(sectionState.open));
  }
  if (sectionPanel) sectionPanel.hidden = !sectionState.open;
  if (sectionShowPlanes) sectionShowPlanes.checked = sectionState.showPlanes;
  if (sectionUnitReadout) {
    sectionUnitReadout.textContent = `${isEs ? "Unidades" : "Units"}: ${unit}`;
  }
  let anyEnabled = false;
  for (const axis of SECTION_AXES) {
    const ax = sectionState.axes[axis];
    if (ax && ax.enabled) anyEnabled = true;
    const ctrl = sectionControls[axis];
    if (!ctrl) continue;
    const val = resolveAxisOffset(ax, axis, fit);
    if (ctrl.row) ctrl.row.classList.toggle("is-disabled", !ax.enabled);
    if (ctrl.enable) ctrl.enable.checked = ax.enabled;
    if (ctrl.flip) {
      ctrl.flip.disabled = !ax.enabled;
      ctrl.flip.setAttribute("aria-pressed", String(ax.flipped));
    }
    if (ctrl.slider) {
      ctrl.slider.disabled = !ax.enabled;
      ctrl.slider.value = String(ax.slider);
      ctrl.slider.setAttribute("aria-valuetext", formatSectionValueText(offsetToDisplayUnit(val, unit), unit));
    }
    if (ctrl.unit) {
      ctrl.unit.textContent = unit;
    }
    if (ctrl.offset) {
      ctrl.offset.disabled = !ax.enabled;
      if (skipOffsetAxis !== axis) {
        ctrl.offset.value = formatOffset(offsetToDisplayUnit(val, unit));
      }
    }
  }
  if (sectionEmptyNotice) {
    sectionEmptyNotice.hidden = anyEnabled;
  }
}

function setSectionUnit(nextUnit) {
  sectionUnit = normalizeUnit(nextUnit);
  syncSectionUI(currentFit());
  publishState();
}

function updateSectionHelpers(fit) {
  const show = sectionState.open && sectionState.showPlanes && viewerState.status === "loaded";
  sectionHelperGroup.visible = show;
  if (!show) return;
  const r = Math.max(fit.radius || 0, 1e-6);
  const size = r * 2.15;
  const eps = r * 1e-3;
  for (const axis of SECTION_AXES) {
    const ax = sectionState.axes[axis];
    const holder = sectionHelpers[axis];
    holder.visible = ax.enabled;
    if (!ax.enabled) continue;
    const at = resolveAxisOffset(ax, axis, fit);
    const nudge = (ax.flipped ? 1 : -1) * eps;
    holder.position.copy(fit.center);
    holder.position[axis] = at + nudge;
    holder.scale.set(size, size, 1);
  }
}

function applySection(skipOffsetAxis = null) {
  const fit = currentFit();
  syncSectionUI(fit, skipOffsetAxis);
  renderer.clippingPlanes = buildClippingPlanes(sectionState, fit, THREE);
  updateSectionHelpers(fit);
  publishState();
  requestRender();
}

if (sectionBtn) {
  sectionBtn.addEventListener("click", () => {
    sectionState.open = !sectionState.open;
    applySection();
  });
}
if (sectionShowPlanes) {
  sectionShowPlanes.addEventListener("change", () => {
    sectionState.showPlanes = sectionShowPlanes.checked;
    applySection();
  });
}
if (sectionResetBtn) {
  sectionResetBtn.addEventListener("click", () => {
    resetSectionState(sectionState);
    applySection();
  });
}
if (sectionEnableXBtn) {
  sectionEnableXBtn.addEventListener("click", () => {
    sectionState.axes.x.enabled = true;
    applySection();
  });
}
for (const axis of SECTION_AXES) {
  const ctrl = sectionControls[axis];
  if (!ctrl) continue;
  if (ctrl.enable) {
    ctrl.enable.addEventListener("change", () => {
      sectionState.axes[axis].enabled = ctrl.enable.checked;
      applySection();
    });
  }
  if (ctrl.flip) {
    ctrl.flip.addEventListener("click", () => {
      sectionState.axes[axis].flipped = !sectionState.axes[axis].flipped;
      applySection();
    });
  }
  if (ctrl.slider) {
    ctrl.slider.addEventListener("input", () => {
      sectionState.axes[axis].slider = Number(ctrl.slider.value);
      sectionState.axes[axis].offset = null;
      applySection();
    });
  }
  if (ctrl.offset) {
    ctrl.offset.addEventListener("input", () => {
      const raw = ctrl.offset.value.trim();
      if (raw === "" || raw === "-" || raw === "." || raw === "-.") return;
      const val = Number(raw);
      if (!Number.isFinite(val)) return;
      const fit = currentFit();
      const offsetMm = displayUnitToOffset(val, sectionUnit);
      sectionState.axes[axis].offset = offsetMm;
      sectionState.axes[axis].slider = offsetToSlider(offsetMm, fit.center[axis], fit.radius);
      applySection(axis);
    });
    ctrl.offset.addEventListener("change", () => {
      applySection();
    });
  }
}

// Display popover: background presets & theme sync, lighting presets,
// edge color, and 0-90 degree crease angle threshold.
const displayToggle = document.getElementById("display-toggle");
const displayPopover = document.getElementById("display-popover");
const displayBgColorInput = document.getElementById("display-bg-color");
const displayEdgeColorInput = document.getElementById("display-edge-color");
const displayEdgeAngleInput = document.getElementById("display-edge-angle");
const displayEdgeAngleValue = document.getElementById("display-edge-angle-value");
const displayOpacityInput = document.getElementById("display-opacity");
const displayOpacityValue = document.getElementById("display-opacity-value");
const displayResetBtn = document.getElementById("display-reset");
let edgeRebuildTimerId = null;

function applyBackground() {
  resolvedBackground = resolveBackgroundColor(
    displaySettings.backgroundPreset,
    displaySettings.customBackground,
    getActiveThemeName(),
  );
  hlrMaterial.color.set(resolvedBackground);
  assemblyScene.setHlrBackgroundColor(resolvedBackground);
  const effectiveEdgeColor = resolveEffectiveEdgeColor(
    displaySettings.edgeColor,
    resolvedBackground,
    displaySettings.renderMode,
  );
  if (edgesObject && edgesObject.material && edgesObject.material.color) {
    edgesObject.material.color.set(effectiveEdgeColor);
  }
  assemblyScene.setEdgeColor(effectiveEdgeColor);
  renderer.setClearColor(resolvedBackground, 1);
  if (typeof renderer.setClearAlpha === "function") {
    renderer.setClearAlpha(1);
  }
  refreshReferenceGrid();
  publishState();
  requestRender();
}

function applyLighting() {
  const light = resolveLightingPreset(displaySettings.lightingPreset);
  hemiLight.intensity = light.hemiIntensity;
  key.intensity = light.keyIntensity;
  publishState();
  requestRender();
}

function applyEdgeColor() {
  const effectiveEdgeColor = resolveEffectiveEdgeColor(
    displaySettings.edgeColor,
    resolvedBackground,
    displaySettings.renderMode,
  );
  if (edgesObject && edgesObject.material && edgesObject.material.color) {
    edgesObject.material.color.set(effectiveEdgeColor);
  }
  assemblyScene.setEdgeColor(effectiveEdgeColor);
  publishState();
  requestRender();
}

function applyXray() {
  const xrayOn = Boolean(displaySettings.xrayEnabled);
  const alpha = clampXrayOpacity(displaySettings.xrayOpacity) / 100;
  if (solidMaterial) {
    solidMaterial.transparent = xrayOn;
    solidMaterial.opacity = xrayOn ? alpha : 1.0;
    solidMaterial.depthWrite = !xrayOn;
    solidMaterial.needsUpdate = true;
  }
  if (edgesObject && edgesObject.material) {
    edgesObject.material.opacity = computeXrayEdgeOpacity(xrayOn, alpha);
  }
  assemblyScene.setXray(xrayOn, alpha);
  publishState();
  requestRender();
  if (snapshotDialog && snapshotDialog.open) {
    updateSnapshotPreview();
  }
}

function setXrayState(enabled, opacityPct = null) {
  const nextEnabled = Boolean(enabled);
  // Render styles are exclusive: X-ray and hidden line never stack.
  if (nextEnabled && showHiddenLine) setHiddenLineMode(false);
  const nextOpacity =
    opacityPct === null ? displaySettings.xrayOpacity : clampXrayOpacity(opacityPct, displaySettings.xrayOpacity);
  displaySettings = {
    ...displaySettings,
    xrayEnabled: nextEnabled,
    xrayOpacity: nextOpacity,
  };
  saveDisplaySettings(safeLocalStorage(), displaySettings);
  syncDisplayControls();
  refreshToggles(viewerState.curveCount);
  applyXray();
}

function stepOpacity(deltaPct) {
  if (els.xrayBtn && els.xrayBtn.disabled) return;
  const currentPct = displaySettings.xrayEnabled ? displaySettings.xrayOpacity : 100;
  const nextPct = currentPct + deltaPct;
  if (nextPct >= 100) {
    setXrayState(false);
  } else {
    setXrayState(true, clampXrayOpacity(nextPct, displaySettings.xrayOpacity));
  }
}

function rebuildPartEdges(angleDeg) {
  if (!meshObject || !edgesObject) return;
  const meshes = meshObject.children.filter((c) => c.isMesh && c.geometry);
  if (meshes.length === 0) return;

  let sourceGeom = null;
  let tempGeom = null;
  if (meshes.length === 1) {
    sourceGeom = meshes[0].geometry;
  } else {
    const posAttr = meshes[0].geometry.getAttribute("position");
    if (!posAttr) return;
    let totalIndices = 0;
    for (const m of meshes) {
      const idx = m.geometry.getIndex();
      if (idx) totalIndices += idx.count;
    }
    const merged = new Uint32Array(totalIndices);
    let offset = 0;
    for (const m of meshes) {
      const idx = m.geometry.getIndex();
      if (!idx) continue;
      merged.set(idx.array, offset);
      offset += idx.count;
    }
    tempGeom = new THREE.BufferGeometry();
    tempGeom.setAttribute("position", posAttr);
    tempGeom.setIndex(new THREE.BufferAttribute(merged, 1));
    sourceGeom = tempGeom;
  }

  const nextEdges = new THREE.EdgesGeometry(sourceGeom, angleDeg);
  if (tempGeom) tempGeom.dispose();
  if (edgesObject.geometry) edgesObject.geometry.dispose();
  edgesObject.geometry = nextEdges;
  if (viewerState.render) {
    viewerState.render = {
      ...viewerState.render,
      creaseEdgeCount: nextEdges.getAttribute("position").count / 2,
    };
  }
  publishState();
  requestRender();
}

function scheduleEdgeAngleRebuild(angleDeg) {
  if (edgeRebuildTimerId !== null) {
    clearTimeout(edgeRebuildTimerId);
  }
  edgeRebuildTimerId = setTimeout(() => {
    edgeRebuildTimerId = null;
    rebuildPartEdges(angleDeg);
    assemblyScene.setEdgeAngle(angleDeg);
    publishState();
    requestRender();
    if (snapshotDialog && snapshotDialog.open) {
      updateSnapshotPreview();
    }
  }, 120);
}

function syncDisplayControls() {
  if (typeof document.querySelectorAll === "function") {
    document.querySelectorAll("[data-bg-preset]").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.bgPreset === displaySettings.backgroundPreset));
    });
    document.querySelectorAll("[data-light-preset]").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.lightPreset === displaySettings.lightingPreset));
    });
  }
  if (displayBgColorInput) {
    displayBgColorInput.value = displaySettings.customBackground;
    const pill = displayBgColorInput.closest ? displayBgColorInput.closest(".display-color-pill") : null;
    if (pill) pill.classList.toggle("active", displaySettings.backgroundPreset === "custom");
  }
  if (displayEdgeColorInput) {
    displayEdgeColorInput.value = displaySettings.edgeColor;
  }
  if (displayEdgeAngleInput) {
    displayEdgeAngleInput.value = String(displaySettings.creaseAngleDeg);
  }
  if (displayEdgeAngleValue) {
    displayEdgeAngleValue.textContent = `${displaySettings.creaseAngleDeg}°`;
  }
  if (els.gridBtn) {
    els.gridBtn.setAttribute("aria-pressed", showReferenceGrid ? "true" : "false");
  }
  const effectiveOpacityPct = displaySettings.xrayEnabled ? displaySettings.xrayOpacity : 100;
  if (displayOpacityInput) {
    displayOpacityInput.value = String(effectiveOpacityPct);
  }
  if (displayOpacityValue) {
    displayOpacityValue.textContent = `${effectiveOpacityPct}%`;
  }
  if (els.xrayBtn) {
    els.xrayBtn.setAttribute("aria-pressed", displaySettings.xrayEnabled ? "true" : "false");
  }
  if (els.hlrBtn) {
    // Hidden line persists across visits and assembly loads never call refreshToggles.
    els.hlrBtn.setAttribute("aria-pressed", showHiddenLine ? "true" : "false");
  }
  if (displayResetBtn) {
    displayResetBtn.disabled = isDefaultDisplaySettings(displaySettings);
  }
}

function resetDisplaySettings() {
  if (edgeRebuildTimerId !== null) {
    clearTimeout(edgeRebuildTimerId);
    edgeRebuildTimerId = null;
  }
  setHiddenLineMode(false);
  displaySettings = { ...DEFAULT_DISPLAY_SETTINGS, showGrid: displaySettings.showGrid };
  saveDisplaySettings(safeLocalStorage(), displaySettings);
  syncDisplayControls();
  refreshToggles(viewerState.curveCount);
  applyBackground();
  applyLighting();
  applyEdgeColor();
  applyXray();
  rebuildPartEdges(displaySettings.creaseAngleDeg);
  assemblyScene.setEdgeAngle(displaySettings.creaseAngleDeg);
  publishState();
  requestRender();
  if (snapshotDialog && snapshotDialog.open) {
    updateSnapshotPreview();
  }
}

function setBackgroundPreset(preset, customHex = null) {
  displaySettings = {
    ...displaySettings,
    backgroundPreset: preset,
    customBackground: customHex ? sanitizeHexColor(customHex, displaySettings.customBackground) : displaySettings.customBackground,
  };
  saveDisplaySettings(safeLocalStorage(), displaySettings);
  syncDisplayControls();
  applyBackground();
  if (snapshotDialog && snapshotDialog.open) {
    updateSnapshotPreview();
  }
}

function closeDisplayPopover() {
  overlayController.closePopover({ restoreFocus: false });
}

if (displayToggle && displayPopover) {
  syncDisplayControls();
  overlayController.registerPopover({
    element: displayPopover,
    trigger: displayToggle,
  });
  // From #1557: tabbing out of the Display control closes the popover.
  const displayControl = typeof displayToggle.closest === "function"
    ? displayToggle.closest(".display-control")
    : null;
  if (displayControl) {
    displayControl.addEventListener("focusout", (ev) => {
      if (ev.relatedTarget && !displayControl.contains(ev.relatedTarget)) closeDisplayPopover();
    });
  }
  if (typeof displayPopover.querySelectorAll === "function") {
    displayPopover.querySelectorAll("[data-bg-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setBackgroundPreset(btn.dataset.bgPreset);
      });
    });
    displayPopover.querySelectorAll("[data-light-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        displaySettings = { ...displaySettings, lightingPreset: btn.dataset.lightPreset };
        saveDisplaySettings(safeLocalStorage(), displaySettings);
        syncDisplayControls();
        applyLighting();
        if (snapshotDialog && snapshotDialog.open) {
          updateSnapshotPreview();
        }
      });
    });
  }
  if (displayBgColorInput) {
    displayBgColorInput.addEventListener("input", () => {
      setBackgroundPreset("custom", displayBgColorInput.value);
    });
  }
  if (displayEdgeColorInput) {
    displayEdgeColorInput.addEventListener("input", () => {
      displaySettings = {
        ...displaySettings,
        edgeColor: sanitizeHexColor(displayEdgeColorInput.value, displaySettings.edgeColor),
      };
      saveDisplaySettings(safeLocalStorage(), displaySettings);
      syncDisplayControls();
      applyEdgeColor();
      if (snapshotDialog && snapshotDialog.open) {
        updateSnapshotPreview();
      }
    });
  }
  if (displayEdgeAngleInput) {
    displayEdgeAngleInput.addEventListener("input", () => {
      const angle = clampCreaseAngle(displayEdgeAngleInput.value, displaySettings.creaseAngleDeg);
      displaySettings = { ...displaySettings, creaseAngleDeg: angle };
      saveDisplaySettings(safeLocalStorage(), displaySettings);
      syncDisplayControls();
      publishState();
      scheduleEdgeAngleRebuild(angle);
    });
  }
  if (displayResetBtn) {
    displayResetBtn.addEventListener("click", resetDisplaySettings);
  }
  if (displayOpacityInput) {
    displayOpacityInput.addEventListener("input", () => {
      const raw = Math.round(Number(displayOpacityInput.value));
      if (!Number.isFinite(raw)) return;
      if (raw >= 100) {
        setXrayState(false);
      } else {
        setXrayState(true, clampXrayOpacity(raw, displaySettings.xrayOpacity));
      }
    });
  }
}

// Sync viewport background when the top-bar theme toggle or OS scheme changes.
document.addEventListener("cardis-theme", () => {
  if (displaySettings.backgroundPreset === "theme") {
    applyBackground();
  }
  if (snapshotDialog && snapshotDialog.open && snapshotBackgroundPreset === "theme") {
    updateSnapshotPreview();
  }
});
if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
  const colorSchemeMedia = window.matchMedia("(prefers-color-scheme: light)");
  const onSchemeChange = () => {
    if (displaySettings.backgroundPreset === "theme") {
      applyBackground();
    }
    if (snapshotDialog && snapshotDialog.open && snapshotBackgroundPreset === "theme") {
      updateSnapshotPreview();
    }
  };
  if (colorSchemeMedia && typeof colorSchemeMedia.addEventListener === "function") {
    colorSchemeMedia.addEventListener("change", onSchemeChange);
  }
}

// Save snapshot dialog: resolution presets, custom size with aspect lock,
// transparent PNG export, live preview, and clipboard copy.
const savePng = document.getElementById("save-png");
const snapshotDialog = document.getElementById("snapshot-dialog");
const snapshotCloseBtn = document.getElementById("snapshot-close");
const snapshotCancelBtn = document.getElementById("snapshot-cancel");
const snapshotCopyBtn = document.getElementById("snapshot-copy");
const snapshotDownloadBtn = document.getElementById("snapshot-download");
const snapshotPreviewImg = document.getElementById("snapshot-preview");
const snapshotCaption = document.getElementById("snapshot-caption");
const snapshotStatus = document.getElementById("snapshot-status");
const snapshotWidthInput = document.getElementById("snapshot-width");
const snapshotHeightInput = document.getElementById("snapshot-height");
const snapshotLockAspect = document.getElementById("snapshot-lock-aspect");
const snapshotTransparent = document.getElementById("snapshot-transparent");
const snapshotBgColorInput = document.getElementById("snapshot-bg-color");
const snapshotIncludeMarkups = document.getElementById("snapshot-include-markups");

let snapshotPreset = "current";
let snapshotAspectRatio = 16 / 9;
let snapshotBackgroundPreset = displaySettings.backgroundPreset;
let snapshotCustomBackground = displaySettings.customBackground;

function getSnapshotBackgroundColor() {
  return resolveBackgroundColor(
    snapshotBackgroundPreset,
    snapshotCustomBackground,
    getActiveThemeName(),
  );
}

function syncSnapshotBackgroundControls() {
  if (snapshotDialog && typeof snapshotDialog.querySelectorAll === "function") {
    snapshotDialog.querySelectorAll("[data-snap-bg]").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.snapBg === snapshotBackgroundPreset));
      btn.disabled = Boolean(snapshotTransparent && snapshotTransparent.checked);
    });
  }
  if (snapshotBgColorInput) {
    snapshotBgColorInput.disabled = Boolean(snapshotTransparent && snapshotTransparent.checked);
    snapshotBgColorInput.value = snapshotCustomBackground;
    const pill = snapshotBgColorInput.closest ? snapshotBgColorInput.closest(".display-color-pill") : null;
    if (pill) pill.classList.toggle("active", snapshotBackgroundPreset === "custom");
  }
}

function getWebGLLimits() {
  const gl = typeof renderer.getContext === "function" ? renderer.getContext() : null;
  if (!gl || typeof gl.getParameter !== "function") return null;
  const maxRb = gl.getParameter(gl.MAX_RENDERBUFFER_SIZE);
  const maxVp = gl.getParameter(gl.MAX_VIEWPORT_DIMS);
  return {
    maxRenderbufferSize: Number(maxRb) || 4096,
    maxViewportWidth: Array.isArray(maxVp) || ArrayBuffer.isView(maxVp) ? Number(maxVp[0]) : 4096,
    maxViewportHeight: Array.isArray(maxVp) || ArrayBuffer.isView(maxVp) ? Number(maxVp[1]) : 4096,
  };
}

function currentCanvasDimensions() {
  const rect = els.canvas.getBoundingClientRect();
  return clampSnapshotDimensions(
    Math.max(1, Math.round(rect.width || els.canvas.width || 640)),
    Math.max(1, Math.round(rect.height || els.canvas.height || 420)),
    getWebGLLimits(),
  );
}

function getSelectedSnapshotDimensions() {
  return clampSnapshotDimensions(
    snapshotWidthInput ? snapshotWidthInput.value : 1920,
    snapshotHeightInput ? snapshotHeightInput.value : 1080,
    getWebGLLimits(),
    currentCanvasDimensions(),
  );
}

function renderOffscreenFrame(width, height, transparent, captureFn, backgroundColor = resolvedBackground) {
  const limits = getWebGLLimits();
  const { width: w, height: h } = clampSnapshotDimensions(width, height, limits, currentCanvasDimensions());
  const clearBg = sanitizeHexColor(backgroundColor, resolvedBackground);
  isCapturingSnapshot = true;
  try {
    renderer.setPixelRatio(1);
    renderer.setSize(w, h, false);
    const aspect = w / h;
    perspCamera.aspect = aspect;
    perspCamera.updateProjectionMatrix();
    orbit.setAspect(aspect);
    orbit.update();
    if (transparent) {
      renderer.setClearColor(clearBg, 0);
      if (typeof renderer.setClearAlpha === "function") {
        renderer.setClearAlpha(0);
      }
      if (showHiddenLine) {
        hlrMaterial.colorWrite = false;
        assemblyScene.setHlrTransparentPass(true);
      }
    } else {
      renderer.setClearColor(clearBg, 1);
      if (typeof renderer.setClearAlpha === "function") {
        renderer.setClearAlpha(1);
      }
    }
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, w, h);
    updateMeasureLabelScales(camera, h);
    renderer.render(scene, camera);
    renderBoundingBoxOverlay(w, h);
    return captureFn(w, h);
  } finally {
    hlrMaterial.colorWrite = true;
    assemblyScene.setHlrTransparentPass(false);
    renderer.setClearColor(resolvedBackground, 1);
    if (typeof renderer.setClearAlpha === "function") {
      renderer.setClearAlpha(1);
    }
    isCapturingSnapshot = false;
    resize();
    if (!els.canvas.hidden) {
      renderFrame();
    }
  }
}

function compositeSnapshotWithCallouts(w, h, includeMarkups) {
  if (!includeMarkups || typeof reviewState === "undefined" || !reviewState) return null;
  if (!reviewState.showCallouts || reviewState.callouts.length === 0) return null;
  if (typeof document === "undefined" || typeof document.createElement !== "function") return null;
  const out = document.createElement("canvas");
  out.width = w;
  out.height = h;
  const ctx = typeof out.getContext === "function" ? out.getContext("2d") : null;
  if (!ctx) return null;
  ctx.drawImage(els.canvas, 0, 0, w, h);
  camera.updateMatrixWorld();
  const vpMatrix = new THREE.Matrix4().multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
  const scale = Math.max(0.75, Math.min(w, h) / 720);
  const layout = computeCalloutLayout(
    reviewState.callouts,
    (pt, vw, vh) => projectWorldPoint(pt, vpMatrix.elements, vw, vh),
    renderer.clippingPlanes,
    w,
    h,
    { showAll: reviewState.showCallouts, scale },
  );
  drawCalloutsToCanvas2D(ctx, layout, w, h, { scale });
  return out;
}

function captureSnapshotDataUrl(width, height, transparent, backgroundColor = resolvedBackground, includeMarkups = true) {
  return renderOffscreenFrame(width, height, transparent, (w, h) => {
    const composited = compositeSnapshotWithCallouts(w, h, includeMarkups);
    const source = composited || els.canvas;
    return typeof source.toDataURL === "function" ? source.toDataURL("image/png") : "";
  }, backgroundColor);
}

function captureSnapshotBlob(width, height, transparent, backgroundColor = resolvedBackground, includeMarkups = true) {
  const limits = getWebGLLimits();
  const { width: w, height: h } = clampSnapshotDimensions(width, height, limits, currentCanvasDimensions());
  const clearBg = sanitizeHexColor(backgroundColor, resolvedBackground);
  isCapturingSnapshot = true;
  return new Promise((resolve) => {
    let restored = false;
    const restore = () => {
      if (restored) return;
      restored = true;
      hlrMaterial.colorWrite = true;
      assemblyScene.setHlrTransparentPass(false);
      renderer.setClearColor(resolvedBackground, 1);
      if (typeof renderer.setClearAlpha === "function") {
        renderer.setClearAlpha(1);
      }
      isCapturingSnapshot = false;
      resize();
      if (!els.canvas.hidden) {
        renderFrame();
      }
    };
    try {
      renderer.setPixelRatio(1);
      renderer.setSize(w, h, false);
      const aspect = w / h;
      perspCamera.aspect = aspect;
      perspCamera.updateProjectionMatrix();
      orbit.setAspect(aspect);
      orbit.update();
      if (transparent) {
        renderer.setClearColor(clearBg, 0);
        if (typeof renderer.setClearAlpha === "function") {
          renderer.setClearAlpha(0);
        }
        if (showHiddenLine) {
          hlrMaterial.colorWrite = false;
          assemblyScene.setHlrTransparentPass(true);
        }
      } else {
        renderer.setClearColor(clearBg, 1);
        if (typeof renderer.setClearAlpha === "function") {
          renderer.setClearAlpha(1);
        }
      }
      renderer.setScissorTest(false);
      renderer.setViewport(0, 0, w, h);
      updateMeasureLabelScales(camera, h);
      renderer.render(scene, camera);
      renderBoundingBoxOverlay(w, h);
      const composited = compositeSnapshotWithCallouts(w, h, includeMarkups);
      const source = composited || els.canvas;
      if (composited) {
        restore();
      }
      if (typeof source.toBlob !== "function") {
        restore();
        resolve(null);
        return;
      }
      source.toBlob((blob) => {
        restore();
        resolve(blob);
      }, "image/png");
    } catch {
      restore();
      resolve(null);
    }
  });
}

function syncSnapshotPresetButtons() {
  if (!snapshotDialog || typeof snapshotDialog.querySelectorAll !== "function") return;
  snapshotDialog.querySelectorAll("[data-snap-preset]").forEach((btn) => {
    btn.setAttribute("aria-pressed", String(btn.dataset.snapPreset === snapshotPreset));
  });
}

function updateSnapshotPreview() {
  if (!snapshotDialog) return;
  const dims = getSelectedSnapshotDimensions();
  const transparent = !!(snapshotTransparent && snapshotTransparent.checked);
  const includeMarkups = snapshotIncludeMarkups ? Boolean(snapshotIncludeMarkups.checked) : true;
  if (snapshotCaption) {
    snapshotCaption.textContent = formatSnapshotCaption(dims.width, dims.height, transparent);
  }
  if (snapshotPreviewImg) {
    const previewDims = computePreviewDimensions(dims.width, dims.height, 640);
    const dataUrl = captureSnapshotDataUrl(
      previewDims.width,
      previewDims.height,
      transparent,
      getSnapshotBackgroundColor(),
      includeMarkups,
    );
    if (dataUrl) {
      snapshotPreviewImg.src = dataUrl;
    }
  }
}

function setSnapshotStatus(text) {
  if (snapshotStatus) snapshotStatus.textContent = text;
}

function selectSnapshotPreset(preset) {
  snapshotPreset = preset;
  const limits = getWebGLLimits();
  if (preset === "current") {
    const cur = currentCanvasDimensions();
    if (snapshotWidthInput) snapshotWidthInput.value = String(cur.width);
    if (snapshotHeightInput) snapshotHeightInput.value = String(cur.height);
    snapshotAspectRatio = cur.width / cur.height;
  } else if (SNAPSHOT_PRESETS[preset]) {
    const clamped = clampSnapshotDimensions(
      SNAPSHOT_PRESETS[preset].width,
      SNAPSHOT_PRESETS[preset].height,
      limits,
    );
    if (snapshotWidthInput) snapshotWidthInput.value = String(clamped.width);
    if (snapshotHeightInput) snapshotHeightInput.value = String(clamped.height);
    snapshotAspectRatio = clamped.width / clamped.height;
  }
  syncSnapshotPresetButtons();
  updateSnapshotPreview();
}

function openSnapshotDialog() {
  if (!snapshotDialog) {
    // Fallback when snapshot dialog element is absent
    const cur = currentCanvasDimensions();
    captureSnapshotBlob(cur.width, cur.height, false).then((blob) => {
      if (!blob) return;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      const base = (viewerState.fileName || "cardis-view").replace(/\.[^.]+$/, "");
      a.download = `${base}.png`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
    return;
  }
  overlayController.openDialog("snapshot", savePng);
}

if (savePng) {
  savePng.addEventListener("click", openSnapshotDialog);
}

if (snapshotDialog) {
  overlayController.registerDialog("snapshot", {
    element: snapshotDialog,
    defaultTrigger: savePng,
    getInitialFocus: () => snapshotCloseBtn || snapshotDownloadBtn,
    onBeforeOpen: () => {
      setSnapshotStatus("");
      snapshotBackgroundPreset = displaySettings.backgroundPreset;
      snapshotCustomBackground = displaySettings.customBackground;
      syncSnapshotBackgroundControls();
      if (snapshotPreset === "current") {
        selectSnapshotPreset("current");
      } else {
        syncSnapshotPresetButtons();
        updateSnapshotPreview();
      }
    },
  });
  const closeDialog = () => {
    overlayController.closeDialog("snapshot");
  };
  if (snapshotCloseBtn) snapshotCloseBtn.addEventListener("click", closeDialog);
  if (snapshotCancelBtn) snapshotCancelBtn.addEventListener("click", closeDialog);
  if (typeof snapshotDialog.querySelectorAll === "function") {
    snapshotDialog.querySelectorAll("[data-snap-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectSnapshotPreset(btn.dataset.snapPreset);
        setSnapshotStatus("");
      });
    });
    snapshotDialog.querySelectorAll("[data-snap-bg]").forEach((btn) => {
      btn.addEventListener("click", () => {
        snapshotBackgroundPreset = btn.dataset.snapBg;
        syncSnapshotBackgroundControls();
        setSnapshotStatus("");
        updateSnapshotPreview();
      });
    });
  }
  if (snapshotBgColorInput) {
    const onSnapshotCustomBg = () => {
      snapshotBackgroundPreset = "custom";
      snapshotCustomBackground = sanitizeHexColor(snapshotBgColorInput.value, snapshotCustomBackground);
      syncSnapshotBackgroundControls();
      setSnapshotStatus("");
      updateSnapshotPreview();
    };
    snapshotBgColorInput.addEventListener("input", onSnapshotCustomBg);
    snapshotBgColorInput.addEventListener("change", onSnapshotCustomBg);
  }
  const onDimChange = (axis) => {
    snapshotPreset = "custom";
    syncSnapshotPresetButtons();
    const limits = getWebGLLimits();
    if (snapshotLockAspect && snapshotLockAspect.checked) {
      const rawVal = axis === "width" ? snapshotWidthInput.value : snapshotHeightInput.value;
      const next = applyAspectLock(axis, rawVal, snapshotAspectRatio, limits);
      snapshotWidthInput.value = String(next.width);
      snapshotHeightInput.value = String(next.height);
    } else {
      const next = clampSnapshotDimensions(snapshotWidthInput.value, snapshotHeightInput.value, limits);
      snapshotWidthInput.value = String(next.width);
      snapshotHeightInput.value = String(next.height);
      snapshotAspectRatio = next.width / next.height;
    }
    setSnapshotStatus("");
    updateSnapshotPreview();
  };
  if (snapshotWidthInput) snapshotWidthInput.addEventListener("change", () => onDimChange("width"));
  if (snapshotHeightInput) snapshotHeightInput.addEventListener("change", () => onDimChange("height"));
  if (snapshotLockAspect) {
    snapshotLockAspect.addEventListener("change", () => {
      if (snapshotLockAspect.checked) {
        const dims = getSelectedSnapshotDimensions();
        snapshotAspectRatio = dims.width / dims.height;
      }
    });
  }
  if (snapshotTransparent) {
    snapshotTransparent.addEventListener("change", () => {
      syncSnapshotBackgroundControls();
      setSnapshotStatus("");
      updateSnapshotPreview();
    });
  }
  if (snapshotIncludeMarkups) {
    snapshotIncludeMarkups.addEventListener("change", () => {
      setSnapshotStatus("");
      updateSnapshotPreview();
    });
  }
  if (snapshotDownloadBtn) {
    snapshotDownloadBtn.addEventListener("click", async () => {
      const dims = getSelectedSnapshotDimensions();
      const transparent = !!(snapshotTransparent && snapshotTransparent.checked);
      const includeMarkups = snapshotIncludeMarkups ? Boolean(snapshotIncludeMarkups.checked) : true;
      snapshotDownloadBtn.disabled = true;
      try {
        const blob = await captureSnapshotBlob(
          dims.width,
          dims.height,
          transparent,
          getSnapshotBackgroundColor(),
          includeMarkups,
        );
        if (!blob) {
          setSnapshotStatus("Could not render snapshot.");
          return;
        }
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        const base = (viewerState.fileName || "cardis-view").replace(/\.[^.]+$/, "");
        a.download = `${base}-${dims.width}x${dims.height}.png`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        setSnapshotStatus("PNG downloaded.");
      } finally {
        snapshotDownloadBtn.disabled = false;
      }
    });
  }
  if (snapshotCopyBtn) {
    snapshotCopyBtn.addEventListener("click", async () => {
      const dims = getSelectedSnapshotDimensions();
      const transparent = !!(snapshotTransparent && snapshotTransparent.checked);
      const includeMarkups = snapshotIncludeMarkups ? Boolean(snapshotIncludeMarkups.checked) : true;
      snapshotCopyBtn.disabled = true;
      try {
        if (
          typeof navigator === "undefined" ||
          !navigator.clipboard ||
          typeof navigator.clipboard.write !== "function" ||
          typeof ClipboardItem === "undefined"
        ) {
          setSnapshotStatus("Could not copy image to clipboard; use Download PNG.");
          return;
        }
        const blob = await captureSnapshotBlob(
          dims.width,
          dims.height,
          transparent,
          getSnapshotBackgroundColor(),
          includeMarkups,
        );
        if (!blob) {
          setSnapshotStatus("Could not render snapshot.");
          return;
        }
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        setSnapshotStatus("Image copied to clipboard.");
      } catch {
        setSnapshotStatus("Could not copy image to clipboard; use Download PNG.");
      } finally {
        snapshotCopyBtn.disabled = false;
      }
    });
  }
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
var pendingPicks = [];
var pendingHasPreview = false;
var pendingGroup = null;
var hoverReticle = null;
var reticleAimMode = false;
var reticleNdc = { x: 0, y: 0 };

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
const measureAimBtn = document.getElementById("measure-aim");
const measurePickBtn = document.getElementById("measure-pick");
const measureClearBtn = document.getElementById("measure-clear");
const measureReadout = document.getElementById("measure-readout");
const measureListBox = document.getElementById("measure-list-box");
const measureList = document.getElementById("measure-list");
const measureUnitNote = document.getElementById("measure-unit-note");
const measureCopyBtn = document.getElementById("measure-copy");
const measureExportCsvBtn = document.getElementById("measure-export-csv");
const measureReticleEl = document.getElementById("measure-reticle");

function disposeObject3D(obj) {
  if (!obj) return;
  obj.traverse((c) => {
    if (c.geometry) c.geometry.dispose();
    if (Array.isArray(c.material)) {
      c.material.forEach((m) => {
        if (!m) return;
        if (m.map) m.map.dispose();
        m.dispose();
      });
    } else if (c.material) {
      if (c.material.map) c.material.map.dispose();
      c.material.dispose();
    }
  });
}

var measureStatusRafId = 0;

function setMeasureStatus(text, isWarn = false) {
  if (!measureReadout) return;
  if (measureStatusRafId) {
    cancelAnimationFrame(measureStatusRafId);
    measureStatusRafId = 0;
  }
  const nextText = text == null ? "" : String(text);
  measureReadout.textContent = "";
  measureReadout.classList.toggle("warn", Boolean(isWarn));
  measureReadout.classList.toggle("sr-only", !nextText);
  if (!nextText) return;
  measureStatusRafId = requestAnimationFrame(() => {
    measureStatusRafId = 0;
    measureReadout.textContent = nextText;
  });
}

function clearPendingPick() {
  pendingPicks = [];
  pendingHasPreview = false;
  if (pendingGroup) {
    scene.remove(pendingGroup);
    disposeObject3D(pendingGroup);
    pendingGroup = null;
  }
  requestRender();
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
  let changed = false;
  if (hoverReticle && hoverReticle.visible) {
    hoverReticle.visible = false;
    changed = true;
  }
  if (pendingHasPreview) {
    drawPendingPick();
    changed = false;
  }
  if (changed) requestRender();
}

function clientToMeasureNdc(ev) {
  const rect = els.canvas.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return null;
  return {
    x: ((ev.clientX - rect.left) / rect.width) * 2 - 1,
    y: -((ev.clientY - rect.top) / rect.height) * 2 + 1,
  };
}

function raycastMeasureAtNdc(ndcX, ndcY) {
  const isAssembly = viewerState.mode === "assembly";
  const pickableMeshes = isAssembly ? assemblyScene.getPickableMeshes() : null;
  if (isAssembly) {
    if (!pickableMeshes || pickableMeshes.length === 0) return null;
  } else if (!meshObject) {
    return null;
  }
  measureNdc.set(ndcX, ndcY);
  measureRaycaster.setFromCamera(measureNdc, camera);
  if (camera.isOrthographicCamera) {
    measureRaycaster.ray.origin.set(measureNdc.x, measureNdc.y, -1).unproject(camera);
  }
  const hits = isAssembly
    ? measureRaycaster.intersectObjects(pickableMeshes, false)
    : measureRaycaster.intersectObject(meshObject, true);
  return firstVisibleHit(hits, renderer.clippingPlanes) || null;
}

function raycastMeasureTarget(ev) {
  const ndc = clientToMeasureNdc(ev);
  if (!ndc) return null;
  return raycastMeasureAtNdc(ndc.x, ndc.y);
}

function hitPartName(hit) {
  let obj = hit && hit.object;
  while (obj) {
    if (obj.userData) {
      if (obj.userData.instanceName) return obj.userData.instanceName;
      if (obj.userData.partNumber) return obj.userData.partNumber;
    }
    obj = obj.parent;
  }
  return "";
}

function updateHoverReticleAtNdc(ndcX, ndcY) {
  const hit = raycastMeasureAtNdc(ndcX, ndcY);
  if (!hit) {
    hideHoverReticle();
    return null;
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
  if (
    (measureMode === "radius" && pendingPicks.length === 2) ||
    (measureMode === "hole_distance" && (pendingPicks.length === 2 || pendingPicks.length === 5))
  ) {
    drawPendingPick(hit.point);
  } else {
    requestRender();
  }
  return hit;
}

function updateHoverReticle(ev) {
  const ndc = clientToMeasureNdc(ev);
  if (!ndc) {
    hideHoverReticle();
    return null;
  }
  return updateHoverReticleAtNdc(ndc.x, ndc.y);
}

function isKeyboardReticleVisible(focusTarget = document.activeElement) {
  if (!measuring) return false;
  if (reticleAimMode) return true;
  return focusTarget === els.canvas || focusTarget === measureAimBtn || focusTarget === measurePickBtn;
}

function syncMeasureReticle({ announce = false, focusTarget = document.activeElement } = {}) {
  const visible = isKeyboardReticleVisible(focusTarget);
  if (!visible) {
    if (measureReticleEl) {
      measureReticleEl.hidden = true;
      measureReticleEl.classList.remove("aiming", "on-surface");
    }
    hideHoverReticle();
    return null;
  }
  const at = reticleAimMode ? reticleNdc : CENTER_RETICLE_NDC;
  const hit = reticleAimMode
    ? updateHoverReticleAtNdc(reticleNdc.x, reticleNdc.y)
    : updateHoverReticleAtNdc(CENTER_RETICLE_NDC.x, CENTER_RETICLE_NDC.y);
  if (measureReticleEl) {
    measureReticleEl.style.left = `${((at.x + 1) * 50).toFixed(2)}%`;
    measureReticleEl.style.top = `${((1 - at.y) * 50).toFixed(2)}%`;
    measureReticleEl.classList.toggle("aiming", reticleAimMode);
    measureReticleEl.classList.toggle("on-surface", Boolean(hit));
    measureReticleEl.hidden = false;
  }
  if (announce) {
    setMeasureStatus(
      formatReticleStatus(hit ? { point: hit.point, partName: hitPartName(hit) } : null, displayUnit),
      false,
    );
  }
  return hit;
}

function setReticleAimMode(active, { announce = false } = {}) {
  reticleAimMode = Boolean(active && measuring);
  if (measureAimBtn) {
    measureAimBtn.setAttribute("aria-pressed", String(reticleAimMode));
  }
  syncMeasureReticle();
  if (announce && measuring) {
    setMeasureStatus(
      reticleAimMode
        ? "Reticle aim on: use Arrow keys to move reticle, Enter or Space to pick"
        : "Reticle aim off: Arrow keys orbit the model",
      false,
    );
  }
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

function circlePlaneBasis(normal) {
  const n = normal.clone().normalize();
  const ref = Math.abs(n.dot(RETICLE_Z)) < 0.9 ? RETICLE_Z : RETICLE_X;
  const u = new THREE.Vector3().crossVectors(ref, n).normalize();
  const v = new THREE.Vector3().crossVectors(n, u).normalize();
  return { u, v };
}

function addCircleRing(group, center, radius, normal, color, opacity = 1, segments = 64) {
  const { u, v } = circlePlaneBasis(normal);
  const pts = [];
  for (let i = 0; i < segments; i++) {
    const a = (i / segments) * Math.PI * 2;
    pts.push(
      center
        .clone()
        .addScaledVector(u, Math.cos(a) * radius)
        .addScaledVector(v, Math.sin(a) * radius),
    );
  }
  const mat = new THREE.LineBasicMaterial({
    color,
    depthTest: false,
    transparent: opacity < 1,
    opacity,
  });
  const ring = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(pts), mat);
  ring.renderOrder = 10;
  group.add(ring);
}

function addCenterCrosshair(group, center, normal, armLen, dotR, color, opacity = 1) {
  const { u, v } = circlePlaneBasis(normal);
  const pts = [
    center.clone().addScaledVector(u, -armLen),
    center.clone().addScaledVector(u, armLen),
    center.clone().addScaledVector(v, -armLen),
    center.clone().addScaledVector(v, armLen),
  ];
  const mat = new THREE.LineBasicMaterial({
    color,
    depthTest: false,
    transparent: opacity < 1,
    opacity,
  });
  const cross = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(pts), mat);
  cross.renderOrder = 11;
  group.add(cross);
  addMarkerDot(group, center, dotR * 0.7, color);
}

function addCircleOverlay(group, circle, points, fitR, dotR, color, { opacity = 1, showRadiusLine = true } = {}) {
  for (const pt of points) {
    addMarkerDot(group, pt, dotR, color);
  }
  addCircleRing(group, circle.center, circle.radius, circle.normal, color, opacity);
  const armLen = Math.max(fitR * 0.025, Math.min(circle.radius * 0.22, fitR * 0.06));
  addCenterCrosshair(group, circle.center, circle.normal, armLen, dotR, color, opacity);
  if (showRadiusLine && points.length > 0) {
    addOverlayLine(group, [circle.center, points[0]], color, Math.min(opacity, 0.75));
  }
}

function drawPendingPick(previewPoint = null) {
  if (pendingGroup) {
    scene.remove(pendingGroup);
    disposeObject3D(pendingGroup);
    pendingGroup = null;
  }
  pendingHasPreview = false;
  if (pendingPicks.length === 0) {
    requestRender();
    return;
  }
  const g = new THREE.Group();
  const fitR = Math.max(currentFit().radius, 1e-6);
  const dotR = fitR * 0.012;

  for (const pick of pendingPicks) {
    addMarkerDot(g, pick.point, dotR, MEASURE_COLOR);
  }

  if ((measureMode === "angle" || measureMode === "parallel") && pendingPicks[0].normal) {
    const tip = pendingPicks[0].point.clone().addScaledVector(pendingPicks[0].normal, fitR * 0.08);
    addOverlayLine(g, [pendingPicks[0].point, tip], MEASURE_COLOR);
  } else if (measureMode === "radius") {
    if (pendingPicks.length === 2) {
      addOverlayLine(g, [pendingPicks[0].point, pendingPicks[1].point], MEASURE_COLOR, 0.45);
      if (previewPoint) {
        const preview = computeCircleFrom3Points(
          pendingPicks[0].point,
          pendingPicks[1].point,
          previewPoint,
        );
        if (preview.valid) {
          addCircleOverlay(
            g,
            preview,
            [],
            fitR,
            dotR * 0.85,
            MEASURE_COLOR,
            { opacity: 0.55, showRadiusLine: false },
          );
          addOverlayLine(g, [preview.center, previewPoint], MEASURE_COLOR, 0.45);
          pendingHasPreview = true;
        }
      }
    }
  } else if (measureMode === "hole_distance") {
    if (pendingPicks.length === 2) {
      addOverlayLine(g, [pendingPicks[0].point, pendingPicks[1].point], MEASURE_COLOR, 0.45);
      if (previewPoint) {
        const preview1 = computeCircleFrom3Points(
          pendingPicks[0].point,
          pendingPicks[1].point,
          previewPoint,
        );
        if (preview1.valid) {
          addCircleOverlay(
            g,
            preview1,
            [],
            fitR,
            dotR * 0.85,
            MEASURE_COLOR,
            { opacity: 0.55, showRadiusLine: false },
          );
          pendingHasPreview = true;
        }
      }
    } else if (pendingPicks.length >= 3) {
      const circle1 = computeCircleFrom3Points(
        pendingPicks[0].point,
        pendingPicks[1].point,
        pendingPicks[2].point,
      );
      if (circle1.valid) {
        addCircleOverlay(g, circle1, [], fitR, dotR, MEASURE_COLOR, {
          opacity: 0.9,
          showRadiusLine: false,
        });
      }
      if (pendingPicks.length === 5) {
        addOverlayLine(g, [pendingPicks[3].point, pendingPicks[4].point], MEASURE_COLOR, 0.45);
        if (previewPoint) {
          const preview2 = computeCircleFrom3Points(
            pendingPicks[3].point,
            pendingPicks[4].point,
            previewPoint,
          );
          if (preview2.valid) {
            addCircleOverlay(
              g,
              preview2,
              [],
              fitR,
              dotR * 0.85,
              MEASURE_COLOR,
              { opacity: 0.55, showRadiusLine: false },
            );
            if (circle1.valid) {
              addOverlayLine(g, [circle1.center, preview2.center], MEASURE_COLOR, 0.55);
            }
            pendingHasPreview = true;
          }
        }
      }
    }
  }

  scene.add(g);
  pendingGroup = g;
  requestRender();
}

function drawRoundedRect(ctx, x, y, width, height, radius) {
  const r = Math.min(radius, width / 2, height / 2);
  ctx.beginPath();
  if (typeof ctx.roundRect === "function") {
    ctx.roundRect(x, y, width, height, r);
  } else {
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + width, y, x + width, y + height, r);
    ctx.arcTo(x + width, y + height, x, y + height, r);
    ctx.arcTo(x, y + height, x, y, r);
    ctx.arcTo(x, y, x + width, y, r);
    ctx.closePath();
  }
}

function makeMeasureLabelSprite(text, isActive) {
  if (!text || typeof document === "undefined" || typeof document.createElement !== "function") {
    return null;
  }
  const canvas = document.createElement("canvas");
  if (!canvas || typeof canvas.getContext !== "function") return null;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;

  const dpr = 2;
  const fontSize = 14 * dpr;
  const padX = 10 * dpr;
  const padY = 6 * dpr;
  const border = 2 * dpr;
  const fontSpec = `700 ${fontSize}px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`;

  ctx.font = fontSpec;
  const measured = ctx.measureText(text);
  const textW = Math.ceil(measured && Number.isFinite(measured.width) ? measured.width : text.length * fontSize * 0.6);
  const width = Math.max(textW + padX * 2 + border * 2, 48 * dpr);
  const height = Math.ceil(fontSize + padY * 2 + border * 2);

  canvas.width = width;
  canvas.height = height;

  ctx.clearRect(0, 0, width, height);
  drawRoundedRect(ctx, border / 2, border / 2, width - border, height - border, height / 2);
  ctx.fillStyle = "rgba(14, 16, 21, 0.88)";
  ctx.fill();
  ctx.lineWidth = border;
  ctx.strokeStyle = isActive ? "#ffc857" : "#ff5a36";
  ctx.stroke();

  ctx.font = fontSpec;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = isActive ? "#fff4d6" : "#f8fafc";
  ctx.fillText(text, width / 2, height / 2 + dpr * 0.5);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.minFilter = THREE.LinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.needsUpdate = true;

  const mat = new THREE.SpriteMaterial({
    map: tex,
    transparent: true,
    depthTest: false,
    depthWrite: false,
  });
  const sprite = new THREE.Sprite(mat);
  sprite.renderOrder = 13;
  sprite.userData = {
    isMeasureLabel: true,
    aspect: width / height,
    pixelHeight: 28,
  };
  return sprite;
}

function updateMeasureLabelScales(activeCamera, viewportHeight) {
  if (
    !activeCamera ||
    !Number.isFinite(viewportHeight) ||
    viewportHeight <= 0 ||
    !Array.isArray(measureEntries) ||
    measureEntries.length === 0
  ) {
    return;
  }
  const camPos = new THREE.Vector3();
  const spritePos = new THREE.Vector3();
  activeCamera.getWorldPosition(camPos);
  const fitR = Math.max(currentFit().radius, 1e-6);
  const minH = Math.max(fitR * 1e-4, 1e-5);
  const maxH = Math.max(fitR * 4, 1000);

  for (const entry of measureEntries) {
    if (!entry || !entry.group) continue;
    for (const child of entry.group.children) {
      if (!child || !child.isSprite || !child.userData || !child.userData.isMeasureLabel) {
        continue;
      }
      const targetPx = child.userData.pixelHeight || 28;
      const aspect = child.userData.aspect || 1;
      let worldHeight = 0;
      if (activeCamera.isOrthographicCamera) {
        const frustumHeight = Math.abs(activeCamera.top - activeCamera.bottom) / Math.max(activeCamera.zoom || 1, 1e-6);
        worldHeight = (targetPx / viewportHeight) * frustumHeight;
      } else {
        child.getWorldPosition(spritePos);
        const dist = Math.max(camPos.distanceTo(spritePos), Math.max(activeCamera.near || 0.01, 1e-3));
        const vFovRad = THREE.MathUtils.degToRad(activeCamera.fov || 50);
        const visibleHeight = 2 * Math.tan(vFovRad / 2) * dist;
        worldHeight = (targetPx / viewportHeight) * visibleHeight;
      }
      if (!Number.isFinite(worldHeight) || worldHeight <= 0) continue;
      worldHeight = Math.min(Math.max(worldHeight, minH), maxH);
      child.scale.set(worldHeight * aspect, worldHeight, 1);
    }
  }
}

function buildEntryOverlay(entry, isActive) {
  const g = new THREE.Group();
  const fitR = Math.max(currentFit().radius, 1e-6);
  const color = isActive ? MEASURE_ACTIVE_COLOR : MEASURE_COLOR;
  const dotR = fitR * (isActive ? 0.016 : 0.012);
  let labelPos = null;

  if (entry.type === "distance") {
    addMarkerDot(g, entry.p1, dotR, color);
    addMarkerDot(g, entry.p2, dotR, color);
    addOverlayLine(g, [entry.p1, entry.p2], color);
    labelPos = new THREE.Vector3().addVectors(entry.p1, entry.p2).multiplyScalar(0.5);
  } else if (entry.type === "angle") {
    const tickLen = fitR * (isActive ? 0.11 : 0.085);
    addMarkerDot(g, entry.p1, dotR, color);
    addMarkerDot(g, entry.p2, dotR, color);
    addOverlayLine(g, [entry.p1, entry.p1.clone().addScaledVector(entry.n1, tickLen)], color);
    addOverlayLine(g, [entry.p2, entry.p2.clone().addScaledVector(entry.n2, tickLen)], color);
    addOverlayLine(g, [entry.p1, entry.p2], color, 0.7);
    labelPos = new THREE.Vector3().addVectors(entry.p1, entry.p2).multiplyScalar(0.5);
  } else if (entry.type === "parallel") {
    addMarkerDot(g, entry.p1, dotR, color);
    addMarkerDot(g, entry.p2, dotR, color);
    addOverlayLine(g, [entry.p1, entry.projectedPoint], color);
    if (entry.projectedPoint.distanceTo(entry.p2) > fitR * 1e-4) {
      addMarkerDot(g, entry.projectedPoint, dotR * 0.65, color);
      addOverlayLine(g, [entry.projectedPoint, entry.p2], color, 0.45);
    }
    labelPos = new THREE.Vector3().addVectors(entry.p1, entry.projectedPoint).multiplyScalar(0.5);
  } else if (entry.type === "radius") {
    addCircleOverlay(
      g,
      { center: entry.center, radius: entry.radiusMm, normal: entry.normal },
      entry.points || [],
      fitR,
      dotR,
      color,
      { opacity: 1, showRadiusLine: true },
    );
    labelPos = entry.center.clone();
  } else if (entry.type === "hole_distance") {
    addCircleOverlay(
      g,
      { center: entry.circle1.center, radius: entry.circle1.radiusMm, normal: entry.circle1.normal },
      entry.circle1.points || [],
      fitR,
      dotR,
      color,
      { opacity: 0.9, showRadiusLine: false },
    );
    addCircleOverlay(
      g,
      { center: entry.circle2.center, radius: entry.circle2.radiusMm, normal: entry.circle2.normal },
      entry.circle2.points || [],
      fitR,
      dotR,
      color,
      { opacity: 0.9, showRadiusLine: false },
    );
    addOverlayLine(g, [entry.circle1.center, entry.circle2.center], color);
    labelPos = new THREE.Vector3().addVectors(entry.circle1.center, entry.circle2.center).multiplyScalar(0.5);
  }

  if (labelPos) {
    const badge = makeMeasureLabelSprite(formatMeasurementBadge(entry, displayUnit), isActive);
    if (badge) {
      badge.position.copy(labelPos);
      badge.renderOrder = 13;
      g.add(badge);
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
  requestRender();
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

function removeMeasurement(id, { restoreFocus = false } = {}) {
  const idx = measureEntries.findIndex((e) => e.id === id);
  if (idx === -1) return;
  const hadListFocus = Boolean(
    restoreFocus ||
      (measureList && document.activeElement && measureList.contains(document.activeElement)),
  );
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
  requestRender();
  const focusPlan = hadListFocus ? nextMeasureFocusTarget(measureEntries, idx) : null;
  renderMeasureList(focusPlan);
}

function renderMeasureList(focusPlan = null) {
  if (measureUnitNote) {
    measureUnitNote.textContent = unitAssumptionNote(displayUnit);
  }
  if (!measureList || !measureListBox) return;
  let prevFocus = null;
  if (!focusPlan && document.activeElement && measureList.contains(document.activeElement)) {
    const row = document.activeElement.closest("li.measure-row");
    if (row && row.dataset.measureId) {
      prevFocus = {
        id: row.dataset.measureId,
        role: document.activeElement.classList.contains("measure-remove")
          ? "measure-remove"
          : "measure-select",
      };
    }
  }
  measureList.innerHTML = "";
  measureListBox.hidden = measureEntries.length === 0;
  measureEntries.forEach((entry, index) => {
    const isActive = entry.id === activeMeasureId;
    const summary = formatMeasurementRow(entry, displayUnit);

    const li = document.createElement("li");
    li.className = "measure-row" + (isActive ? " active" : "");
    li.dataset.measureId = String(entry.id);

    const selectBtn = document.createElement("button");
    selectBtn.type = "button";
    selectBtn.className = "measure-select";
    selectBtn.setAttribute("aria-pressed", String(isActive));
    selectBtn.textContent = summary;
    selectBtn.addEventListener("click", () => setActiveMeasurement(entry.id));

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "measure-remove";
    removeBtn.setAttribute("aria-label", formatRemoveMeasurementLabel(index + 1, summary));
    removeBtn.textContent = "×";
    removeBtn.addEventListener("click", () => {
      removeMeasurement(entry.id, { restoreFocus: true });
    });

    li.appendChild(selectBtn);
    li.appendChild(removeBtn);
    measureList.appendChild(li);
  });
  if (focusPlan) {
    if (focusPlan.type === "select") {
      const row =
        measureList.querySelector(`li[data-measure-id="${focusPlan.id}"]`) || measureList.lastElementChild;
      const targetBtn = row?.querySelector(".measure-select");
      (targetBtn || measureBtn)?.focus();
    } else {
      measureBtn?.focus();
    }
  } else if (prevFocus) {
    const target =
      measureList.querySelector(`li[data-measure-id="${prevFocus.id}"] .${prevFocus.role}`) ||
      measureList.querySelector(`li[data-measure-id="${prevFocus.id}"] .measure-select`) ||
      measureList.querySelector("li.measure-row .measure-select");
    (target || measureBtn)?.focus();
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
  requestRender();
  renderMeasureList();
  setMeasureStatus(measuring ? measurePrompt(measureMode, 0) : "", false);
}

function setMeasureUnit(nextUnit) {
  setDisplayUnit(nextUnit);
}

function appendMeasurement(entry) {
  entry.id = measureNextId++;
  const prevActiveId = activeMeasureId;
  activeMeasureId = entry.id;
  const prevActive = measureEntries.find((e) => e.id === prevActiveId);
  if (prevActive) rebuildEntryOverlay(prevActive);
  entry.group = buildEntryOverlay(entry, true);
  scene.add(entry.group);
  requestRender();
  measureEntries.push(entry);
  renderMeasureList();
  setMeasureStatus(formatMeasurementRow(entry, displayUnit), false);
}

function measureAtNdc(ndcX, ndcY, { source = "pointer" } = {}) {
  const hit = raycastMeasureAtNdc(ndcX, ndcY);
  if (!hit) {
    setMeasureStatus(
      source === "keyboard"
        ? "Measure: reticle missed the model; aim over the model and try again"
        : "Measure: that tap missed the model, try again",
      true,
    );
    return;
  }
  const point = hit.point.clone();
  const normal = worldFaceNormal(hit);
  if ((measureMode === "angle" || measureMode === "parallel") && !normal) {
    setMeasureStatus("Measure: could not read a face normal on that triangle, try another face", true);
    return;
  }

  const isExploded = viewerState.mode === "assembly" && assemblyScene.explodedScale > 0;

  if (measureMode === "radius") {
    if (pendingPicks.length < 2) {
      pendingPicks.push({ point, normal });
      drawPendingPick();
      setMeasureStatus(measurePrompt("radius", pendingPicks.length), false);
      return;
    }
    const p1 = pendingPicks[0].point;
    const p2 = pendingPicks[1].point;
    const fit = computeCircleFrom3Points(p1, p2, point);
    clearPendingPick();
    if (!fit.valid) {
      setMeasureStatus(fit.message, true);
      return;
    }
    appendMeasurement({
      type: "radius",
      points: [p1, p2, point],
      center: fit.center,
      centerMm: { x: fit.center.x, y: fit.center.y, z: fit.center.z },
      normal: fit.normal,
      radiusMm: fit.radius,
      diameterMm: fit.diameter,
      arcSpanDeg: fit.arcSpanDeg,
      exploded: isExploded,
    });
    return;
  }

  if (measureMode === "hole_distance") {
    if (pendingPicks.length < 2) {
      pendingPicks.push({ point, normal });
      drawPendingPick();
      setMeasureStatus(measurePrompt("hole_distance", pendingPicks.length), false);
      return;
    }
    if (pendingPicks.length === 2) {
      const fit1 = computeCircleFrom3Points(
        pendingPicks[0].point,
        pendingPicks[1].point,
        point,
      );
      if (!fit1.valid) {
        clearPendingPick();
        setMeasureStatus(fit1.message, true);
        return;
      }
      pendingPicks.push({ point, normal });
      drawPendingPick();
      setMeasureStatus(measurePrompt("hole_distance", 3), false);
      return;
    }
    if (pendingPicks.length < 5) {
      pendingPicks.push({ point, normal });
      drawPendingPick();
      setMeasureStatus(measurePrompt("hole_distance", pendingPicks.length), false);
      return;
    }
    const fit2 = computeCircleFrom3Points(
      pendingPicks[3].point,
      pendingPicks[4].point,
      point,
    );
    if (!fit2.valid) {
      pendingPicks = pendingPicks.slice(0, 3);
      drawPendingPick();
      setMeasureStatus(fit2.message, true);
      return;
    }
    const c1Pts = [pendingPicks[0].point, pendingPicks[1].point, pendingPicks[2].point];
    const c2Pts = [pendingPicks[3].point, pendingPicks[4].point, point];
    const fit1 = computeCircleFrom3Points(c1Pts[0], c1Pts[1], c1Pts[2]);
    clearPendingPick();
    if (!fit1.valid) {
      setMeasureStatus(fit1.message, true);
      return;
    }
    const { distance, dx, dy, dz } = computeDistance(fit1.center, fit2.center);
    appendMeasurement({
      type: "hole_distance",
      circle1: {
        points: c1Pts,
        center: fit1.center,
        normal: fit1.normal,
        radiusMm: fit1.radius,
        diameterMm: fit1.diameter,
      },
      circle2: {
        points: c2Pts,
        center: fit2.center,
        normal: fit2.normal,
        radiusMm: fit2.radius,
        diameterMm: fit2.diameter,
      },
      distanceMm: distance,
      dxMm: dx,
      dyMm: dy,
      dzMm: dz,
      exploded: isExploded,
    });
    return;
  }

  if (pendingPicks.length === 0) {
    pendingPicks.push({ point, normal });
    drawPendingPick();
    setMeasureStatus(measurePrompt(measureMode, 1), false);
    return;
  }

  const first = pendingPicks[0];
  clearPendingPick();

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

function measureAt(ev) {
  const ndc = clientToMeasureNdc(ev);
  if (!ndc) {
    setMeasureStatus("Measure: that tap missed the model, try again", true);
    return;
  }
  measureAtNdc(ndc.x, ndc.y, { source: "pointer" });
}


function setMeasuring(active) {
  measuring = Boolean(active);
  if (measureBtn) measureBtn.setAttribute("aria-pressed", String(measuring));
  if (els.canvas) els.canvas.classList.toggle("measuring", measuring);
  if (measureTools) measureTools.hidden = !measuring;
  clearPendingPick();
  if (measuring && viewportContextMenu) viewportContextMenu.close();
  if (measuring && typeof setCalloutPlacementMode === "function") setCalloutPlacementMode(false);
  reticleNdc = { x: 0, y: 0 };
  setReticleAimMode(false);
  if (!measuring) {
    hideHoverReticle();
    setMeasureStatus("", false);
  } else {
    setMeasureStatus(measurePrompt(measureMode, 0), false);
  }
}

if (measureBtn) {
  measureBtn.addEventListener("click", () => {
    setMeasuring(measureBtn.getAttribute("aria-pressed") !== "true");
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

  if (measureAimBtn) {
    measureAimBtn.addEventListener("click", () => {
      if (!measuring) return;
      setReticleAimMode(!reticleAimMode, { announce: true });
    });
    measureAimBtn.addEventListener("focus", () => {
      if (measuring) syncMeasureReticle({ focusTarget: measureAimBtn });
    });
    measureAimBtn.addEventListener("blur", (ev) => {
      if (measuring) syncMeasureReticle({ focusTarget: ev.relatedTarget });
    });
  }

  if (measurePickBtn) {
    measurePickBtn.addEventListener("click", () => {
      if (!measuring) return;
      measureAtNdc(reticleNdc.x, reticleNdc.y, { source: "keyboard" });
      syncMeasureReticle({ focusTarget: measurePickBtn });
    });
    measurePickBtn.addEventListener("focus", () => {
      if (measuring) syncMeasureReticle({ focusTarget: measurePickBtn });
    });
    measurePickBtn.addEventListener("blur", (ev) => {
      if (measuring) syncMeasureReticle({ focusTarget: ev.relatedTarget });
    });
  }

  if (measureClearBtn) {
    measureClearBtn.addEventListener("click", () => clearMeasure());
  }
  // The toolbar's Clear hides with Measure mode; the saved list outlives it.
  document.getElementById("measure-clear-all")?.addEventListener("click", () => {
    clearMeasure();
    document.getElementById("measure-toggle")?.focus();
  });

  if (measureCopyBtn) {
    measureCopyBtn.addEventListener("click", async () => {
      if (measureEntries.length === 0) return;
      const text = formatMeasurementsText(measureEntries, displayUnit);
      if (
        typeof navigator === "undefined" ||
        !navigator.clipboard ||
        typeof navigator.clipboard.writeText !== "function"
      ) {
        setMeasureStatus("Clipboard unavailable; use Export CSV.", true);
        return;
      }
      try {
        await navigator.clipboard.writeText(text);
        setMeasureStatus("Measurements copied to clipboard.", false);
      } catch {
        setMeasureStatus("Could not copy measurements; use Export CSV.", true);
      }
    });
  }

  if (measureExportCsvBtn) {
    measureExportCsvBtn.addEventListener("click", () => {
      if (measureEntries.length === 0) return;
      const csv = formatMeasurementsCsv(measureEntries, displayUnit);
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "measurements.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setMeasureStatus("Measurements exported as measurements.csv.", false);
    });
  }

  els.canvas.addEventListener("focus", () => {
    if (measuring) syncMeasureReticle({ focusTarget: els.canvas });
  });

  els.canvas.addEventListener("blur", (ev) => {
    if (measuring) syncMeasureReticle({ focusTarget: ev.relatedTarget });
  });

  els.canvas.addEventListener("keydown", (ev) => {
    if (!measuring || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (ev.key === "Escape" && pendingPicks.length > 0) {
      ev.preventDefault();
      clearPendingPick();
      setMeasureStatus(measurePrompt(measureMode, 0), false);
      return;
    }
    if (ev.key === "Home") {
      ev.preventDefault();
      reticleNdc = { x: 0, y: 0 };
      syncMeasureReticle({ announce: true, focusTarget: els.canvas });
      return;
    }
    if (reticleAimMode) {
      const next = nudgeReticleNdc(reticleNdc, ev.key, ev.shiftKey);
      if (next) {
        ev.preventDefault();
        reticleNdc = next;
        syncMeasureReticle({ announce: true, focusTarget: els.canvas });
        return;
      }
    }
    if (ev.key !== "Enter" && ev.key !== " ") return;
    if (
      (snapshotDialog && snapshotDialog.open) ||
      isAnyModalOpen() ||
      (exportDialog && exportDialog.isOpen()) ||
      (displayPopover && !displayPopover.hidden)
    ) {
      return;
    }
    ev.preventDefault();
    // Aim mode picks under the moved reticle; otherwise the view center.
    if (reticleAimMode) {
      measureAtNdc(reticleNdc.x, reticleNdc.y, { source: "keyboard" });
    } else {
      measureAtNdc(CENTER_RETICLE_NDC.x, CENTER_RETICLE_NDC.y, { source: "keyboard" });
    }
    syncMeasureReticle({ focusTarget: els.canvas });
  });

  let down = null;
  let hoverQueued = false;
  let lastHoverEvent = null;
  let lastHoverTime = 0;

  els.canvas.addEventListener("pointerdown", (ev) => {
    hideHoverReticle();
    if (ev.button !== 0 || ev.shiftKey || (ev.buttons & 4)) {
      down = null;
      return;
    }
    down = { x: ev.clientX, y: ev.clientY, t: performance.now(), id: ev.pointerId };
  });

  els.canvas.addEventListener("pointermove", (ev) => {
    const pickingSurface = measuring || Boolean(typeof reviewState !== "undefined" && reviewState.placingCallout);
    if (!pickingSurface) return;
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
      const activePick = measuring || Boolean(typeof reviewState !== "undefined" && reviewState.placingCallout);
      if (!activePick || down || !lastHoverEvent) return;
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
    const placing = Boolean(typeof reviewState !== "undefined" && reviewState.placingCallout);
    if ((!measuring && !placing) || ev.button !== 0 || ev.shiftKey || (ev.buttons & 4) || !d || d.id !== ev.pointerId) return;
    if (Math.hypot(ev.clientX - d.x, ev.clientY - d.y) > 6 || performance.now() - d.t > 500) return;
    if (placing && typeof placeCalloutAt === "function") {
      placeCalloutAt(ev);
    } else if (measuring) {
      measureAt(ev);
    }
  });
}

// ---- Saved Views & 3D Text Callouts (Views & Markups) ----
var reviewState = createReviewState();
const reviewBtn = document.getElementById("review-toggle");
const reviewPanel = document.getElementById("review-panel");
const reviewStatus = document.getElementById("review-status");
const reviewExportBtn = document.getElementById("review-export-json");
const reviewImportBtn = document.getElementById("review-import-json");
const reviewImportInput = document.getElementById("review-import-input");
const reviewViewNameInput = document.getElementById("review-view-name");
const reviewSaveViewBtn = document.getElementById("review-save-view");
const reviewViewsList = document.getElementById("review-views-list");
const reviewViewsEmpty = document.getElementById("review-views-empty");
const calloutPlaceBtn = document.getElementById("callout-place-toggle");
const calloutShowAll = document.getElementById("callout-show-all");
const reviewCalloutsList = document.getElementById("review-callouts-list");
const reviewCalloutsEmpty = document.getElementById("review-callouts-empty");
const shareExportReviewBtn = document.getElementById("share-export-review-btn");

let editingViewId = null;
let editingCalloutId = null;
const calloutVpMatrix = new THREE.Matrix4();
const SVG_NS = "http://www.w3.org/2000/svg";

function setReviewStatus(text, isError = false) {
  if (!reviewStatus) return;
  if (!text) {
    reviewStatus.textContent = "";
    reviewStatus.hidden = true;
    reviewStatus.classList.remove("is-error");
    return;
  }
  reviewStatus.textContent = text;
  reviewStatus.classList.toggle("is-error", Boolean(isError));
  reviewStatus.hidden = false;
}

function exitMeasureModeCleanly() {
  if (!measuring) return;
  measuring = false;
  if (measureBtn) measureBtn.setAttribute("aria-pressed", "false");
  if (els.canvas) els.canvas.classList.remove("measuring");
  if (measureTools) measureTools.hidden = true;
  clearPendingPick();
  hideHoverReticle();
  setMeasureStatus("", false);
}

function setCalloutPlacementMode(active) {
  const next = Boolean(active);
  if (next) {
    exitMeasureModeCleanly();
  }
  reviewState.placingCallout = next;
  if (calloutPlaceBtn) {
    calloutPlaceBtn.setAttribute("aria-pressed", String(next));
    calloutPlaceBtn.textContent = next ? "Done placing" : "Place callout";
  }
  if (els.canvas) {
    els.canvas.classList.toggle("placing-callout", next);
  }
  if (next) {
    setReviewStatus("Click any visible model surface to place a 3D callout.", false);
  } else {
    hideHoverReticle();
  }
  publishState();
}

function clearElementChildren(el) {
  if (!el) return;
  if (typeof el.replaceChildren === "function") {
    el.replaceChildren();
  } else if ("innerHTML" in el) {
    el.innerHTML = "";
  }
}

function clearReviewSession() {
  editingViewId = null;
  editingCalloutId = null;
  reviewState.open = false;
  resetReviewState(reviewState);
  setCalloutPlacementMode(false);
  if (reviewBtn) reviewBtn.setAttribute("aria-pressed", "false");
  if (reviewPanel) reviewPanel.hidden = true;
  if (calloutShowAll) calloutShowAll.checked = true;
  if (reviewViewNameInput) reviewViewNameInput.value = "";
  setReviewStatus("", false);
  if (els.calloutOverlay) els.calloutOverlay.hidden = true;
  clearElementChildren(els.calloutLines);
  clearElementChildren(els.calloutPins);
  renderReviewViewsList();
  renderReviewCalloutsList();
}

function applyExplodedScaleForReview(scale) {
  if (viewerState.mode !== "assembly" || !assemblyScene) return;
  const clamped = Math.max(0, Math.min(3, Number(scale) || 0));
  assemblyScene.setExplodedScale(clamped);
  if (assemblyUI) {
    assemblyUI.explodedScale = clamped;
    if (assemblyUI.sliderInputEl) assemblyUI.sliderInputEl.value = clamped.toFixed(2);
    if (assemblyUI.sliderValEl) assemblyUI.sliderValEl.textContent = clamped.toFixed(2);
  }
  const sliderEl = document.getElementById("explode-slider");
  const valueEl = document.getElementById("explode-value");
  if (sliderEl) sliderEl.value = clamped.toFixed(2);
  if (valueEl) valueEl.textContent = clamped.toFixed(2);
}

function currentReviewSnapshotPayload() {
  return {
    pose: orbit.pose(),
    projection: projectionMode,
    section: captureSectionSnapshot(currentSectionState()),
    explodedScale: viewerState.mode === "assembly" ? Number(assemblyScene.explodedScale) || 0 : 0,
  };
}

function restoreSavedView(id) {
  const view = reviewState.views.find((v) => v.id === id);
  if (!view) return;
  reviewState.activeViewId = view.id;
  setProjection(view.projection);
  applySectionSnapshot(sectionState, view.section);
  applySection();
  applyExplodedScaleForReview(view.explodedScale);
  orbit.setPose(view.pose);
  renderReviewViewsList();
  requestRender();
  publishState();
  setReviewStatus(`Restored view "${view.name}".`, false);
}

function focusCallout(id) {
  const c = reviewState.callouts.find((item) => item.id === id);
  if (!c) return;
  reviewState.activeCalloutId = c.id;
  const cur = orbit.pose();
  const fitR = Math.max(currentFit().radius, 1e-3);
  const nextRadius = Math.min(cur.radius, fitR * 2.2);
  orbit.setPose({
    az: cur.az,
    pol: cur.pol,
    radius: Math.max(nextRadius, fitR * 0.25),
    target: [c.position[0], c.position[1], c.position[2]],
    up: cur.up,
  });
  renderReviewCalloutsList();
  requestRender();
  publishState();
}

function placeCalloutAt(ev) {
  const hit = raycastMeasureTarget(ev);
  if (!hit) {
    setReviewStatus("Callout placement missed the model; click directly on a visible surface.", true);
    return;
  }
  const normalVec = worldFaceNormal(hit);
  const created = createCallout(reviewState, {
    position: [hit.point.x, hit.point.y, hit.point.z],
    normal: normalVec ? [normalVec.x, normalVec.y, normalVec.z] : null,
    text: "",
    visible: true,
  });
  if (!created) return;
  const num = reviewState.callouts.length;
  editingCalloutId = created.id;
  renderReviewCalloutsList();
  syncCalloutOverlay();
  publishState();
  setReviewStatus(`Placed callout #${num}.`, false);
  const editInput = reviewCalloutsList && reviewCalloutsList.querySelector(`input[data-callout-edit="${created.id}"]`);
  if (editInput && typeof editInput.focus === "function") {
    editInput.focus();
    if (typeof editInput.select === "function") editInput.select();
  }
}

function hiddenReasonLabel(reason) {
  if (reason === "clipped") return "Clipped";
  if (reason === "behind") return "Off-screen";
  if (reason === "hidden") return "Hidden";
  return "";
}

function syncCalloutOverlay() {
  if (!els.calloutOverlay || !els.calloutLines || !els.calloutPins) return;
  if (els.canvas.hidden || !reviewState || reviewState.callouts.length === 0) {
    els.calloutOverlay.hidden = true;
    clearElementChildren(els.calloutLines);
    clearElementChildren(els.calloutPins);
    return;
  }
  const rect = els.canvas.getBoundingClientRect();
  const w = Math.max(1, Math.round(rect.width || els.canvas.clientWidth || 0));
  const h = Math.max(1, Math.round(rect.height || els.canvas.clientHeight || 0));
  if (w <= 0 || h <= 0) return;

  camera.updateMatrixWorld();
  calloutVpMatrix.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
  const layout = computeCalloutLayout(
    reviewState.callouts,
    (pt, vw, vh) => projectWorldPoint(pt, calloutVpMatrix.elements, vw, vh),
    renderer.clippingPlanes,
    w,
    h,
    { showAll: reviewState.showCallouts, scale: 1 },
  );

  // Update hidden/clipped status badges on panel list rows in place (preserves focus)
  if (reviewCalloutsList && typeof reviewCalloutsList.querySelector === "function") {
    for (const item of layout) {
      const badge = reviewCalloutsList.querySelector(`[data-callout-status="${item.id}"]`);
      if (!badge) continue;
      const lbl = hiddenReasonLabel(item.hiddenReason);
      badge.textContent = lbl;
      badge.hidden = !lbl;
    }
  }

  const visibleItems = layout.filter((item) => item.visible);
  if (visibleItems.length === 0) {
    els.calloutOverlay.hidden = true;
    clearElementChildren(els.calloutLines);
    clearElementChildren(els.calloutPins);
    return;
  }

  els.calloutOverlay.hidden = false;
  if (typeof els.calloutLines.setAttribute === "function") {
    els.calloutLines.setAttribute("viewBox", `0 0 ${w} ${h}`);
  }
  clearElementChildren(els.calloutLines);
  clearElementChildren(els.calloutPins);
  const lineTarget = typeof document.createDocumentFragment === "function"
    ? document.createDocumentFragment()
    : els.calloutLines;
  const pinTarget = typeof document.createDocumentFragment === "function"
    ? document.createDocumentFragment()
    : els.calloutPins;

  for (const item of visibleItems) {
    const isActive = item.id === reviewState.activeCalloutId;
    if (typeof document.createElementNS === "function") {
      const halo = document.createElementNS(SVG_NS, "line");
      halo.setAttribute("class", "callout-leader-halo");
      halo.setAttribute("x1", String(item.anchorX));
      halo.setAttribute("y1", String(item.anchorY));
      halo.setAttribute("x2", String(item.attachX));
      halo.setAttribute("y2", String(item.attachY));
      lineTarget.appendChild(halo);

      const line = document.createElementNS(SVG_NS, "line");
      line.setAttribute("class", "callout-leader-line");
      line.setAttribute("x1", String(item.anchorX));
      line.setAttribute("y1", String(item.anchorY));
      line.setAttribute("x2", String(item.attachX));
      line.setAttribute("y2", String(item.attachY));
      lineTarget.appendChild(line);
    }

    const dot = document.createElement("button");
    dot.type = "button";
    dot.className = isActive ? "callout-pin-dot is-active" : "callout-pin-dot";
    dot.style.left = `${item.anchorX}px`;
    dot.style.top = `${item.anchorY}px`;
    dot.textContent = String(item.index);
    dot.setAttribute("aria-label", `Focus callout #${item.index}`);
    dot.dataset.calloutPin = item.id;
    dot.addEventListener("pointerdown", (ev) => ev.stopPropagation());
    dot.addEventListener("click", () => {
      reviewState.activeCalloutId = item.id;
      if (!reviewState.open && reviewPanel && reviewBtn) {
        reviewState.open = true;
        reviewPanel.hidden = false;
        reviewBtn.setAttribute("aria-pressed", "true");
      }
      renderReviewCalloutsList();
      syncCalloutOverlay();
      publishState();
    });
    pinTarget.appendChild(dot);

    const labelBtn = document.createElement("button");
    labelBtn.type = "button";
    labelBtn.className = isActive ? "callout-label-btn is-active" : "callout-label-btn";
    labelBtn.style.left = `${item.boxX}px`;
    labelBtn.style.top = `${item.boxY}px`;
    labelBtn.textContent = `${item.index}. ${item.text}`;
    labelBtn.title = item.text;
    labelBtn.dataset.calloutLabel = item.id;
    labelBtn.addEventListener("pointerdown", (ev) => ev.stopPropagation());
    labelBtn.addEventListener("click", () => {
      reviewState.activeCalloutId = item.id;
      if (!reviewState.open && reviewPanel && reviewBtn) {
        reviewState.open = true;
        reviewPanel.hidden = false;
        reviewBtn.setAttribute("aria-pressed", "true");
      }
      renderReviewCalloutsList();
      syncCalloutOverlay();
      publishState();
    });
    pinTarget.appendChild(labelBtn);
  }

  if (lineTarget !== els.calloutLines) els.calloutLines.appendChild(lineTarget);
  if (pinTarget !== els.calloutPins) els.calloutPins.appendChild(pinTarget);
}

function renderReviewViewsList() {
  if (!reviewViewsList) return;
  if (reviewViewsEmpty) reviewViewsEmpty.hidden = reviewState.views.length > 0;
  clearElementChildren(reviewViewsList);
  if (reviewState.views.length === 0) return;
  const frag = typeof document.createDocumentFragment === "function"
    ? document.createDocumentFragment()
    : reviewViewsList;
  for (let i = 0; i < reviewState.views.length; i++) {
    const view = reviewState.views[i];
    const li = document.createElement("li");
    li.className = view.id === reviewState.activeViewId ? "review-row is-active" : "review-row";
    li.dataset.viewId = view.id;

    const main = document.createElement("div");
    main.className = "review-row-main";

    if (editingViewId === view.id) {
      const input = document.createElement("input");
      input.type = "text";
      input.className = "review-inline-edit";
      input.maxLength = 80;
      input.value = view.name;
      input.setAttribute("aria-label", "Saved view name");
      const commitRename = () => {
        const res = renameSavedView(reviewState, view.id, input.value);
        editingViewId = null;
        renderReviewViewsList();
        if (res) setReviewStatus(`Renamed view to "${res.name}".`, false);
      };
      input.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          commitRename();
        } else if (ev.key === "Escape") {
          ev.preventDefault();
          editingViewId = null;
          renderReviewViewsList();
        }
      });
      main.appendChild(input);

      const actions = document.createElement("div");
      actions.className = "review-row-actions";
      const saveBtn = document.createElement("button");
      saveBtn.type = "button";
      saveBtn.className = "review-btn review-btn-sm review-btn-accent";
      saveBtn.textContent = "Save";
      saveBtn.addEventListener("click", commitRename);
      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "review-btn review-btn-sm";
      cancelBtn.textContent = "Cancel";
      cancelBtn.addEventListener("click", () => {
        editingViewId = null;
        renderReviewViewsList();
      });
      actions.append(saveBtn, cancelBtn);
      li.append(main, actions);
    } else {
      const restoreBtn = document.createElement("button");
      restoreBtn.type = "button";
      restoreBtn.className = "review-row-trigger";
      restoreBtn.textContent = view.name;
      restoreBtn.title = view.name;
      restoreBtn.addEventListener("click", () => restoreSavedView(view.id));
      main.appendChild(restoreBtn);

      const actions = document.createElement("div");
      actions.className = "review-row-actions";

      const upBtn = document.createElement("button");
      upBtn.type = "button";
      upBtn.className = "review-btn review-btn-sm";
      upBtn.textContent = "↑";
      upBtn.setAttribute("aria-label", "Move view up");
      upBtn.disabled = i === 0;
      upBtn.addEventListener("click", () => {
        if (moveSavedView(reviewState, view.id, -1)) renderReviewViewsList();
      });

      const downBtn = document.createElement("button");
      downBtn.type = "button";
      downBtn.className = "review-btn review-btn-sm";
      downBtn.textContent = "↓";
      downBtn.setAttribute("aria-label", "Move view down");
      downBtn.disabled = i === reviewState.views.length - 1;
      downBtn.addEventListener("click", () => {
        if (moveSavedView(reviewState, view.id, 1)) renderReviewViewsList();
      });

      const updateBtn = document.createElement("button");
      updateBtn.type = "button";
      updateBtn.className = "review-btn review-btn-sm";
      updateBtn.textContent = "Update";
      updateBtn.addEventListener("click", () => {
        const res = updateSavedView(reviewState, view.id, currentReviewSnapshotPayload());
        renderReviewViewsList();
        if (res) setReviewStatus(`Updated view "${res.name}".`, false);
      });

      const renameBtn = document.createElement("button");
      renameBtn.type = "button";
      renameBtn.className = "review-btn review-btn-sm";
      renameBtn.textContent = "Rename";
      renameBtn.addEventListener("click", () => {
        editingViewId = view.id;
        renderReviewViewsList();
        const inp = reviewViewsList.querySelector(`li[data-view-id="${view.id}"] input`);
        if (inp && typeof inp.focus === "function") {
          inp.focus();
          if (typeof inp.select === "function") inp.select();
        }
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "review-btn review-btn-sm review-btn-danger";
      delBtn.textContent = "Delete";
      delBtn.addEventListener("click", () => {
        if (deleteSavedView(reviewState, view.id)) {
          renderReviewViewsList();
          publishState();
          setReviewStatus("Deleted saved view.", false);
        }
      });

      actions.append(upBtn, downBtn, updateBtn, renameBtn, delBtn);
      li.append(main, actions);
    }
    frag.appendChild(li);
  }
  if (frag !== reviewViewsList) reviewViewsList.appendChild(frag);
}

function renderReviewCalloutsList() {
  if (!reviewCalloutsList) return;
  if (reviewCalloutsEmpty) reviewCalloutsEmpty.hidden = reviewState.callouts.length > 0;
  clearElementChildren(reviewCalloutsList);
  if (reviewState.callouts.length === 0) return;
  const frag = typeof document.createDocumentFragment === "function"
    ? document.createDocumentFragment()
    : reviewCalloutsList;
  for (let i = 0; i < reviewState.callouts.length; i++) {
    const c = reviewState.callouts[i];
    const num = i + 1;
    const li = document.createElement("li");
    li.className = c.id === reviewState.activeCalloutId ? "review-row is-active" : "review-row";
    li.dataset.calloutId = c.id;

    const main = document.createElement("div");
    main.className = "review-row-main";

    const badge = document.createElement("span");
    badge.className = "review-row-badge";
    badge.textContent = String(num);
    main.appendChild(badge);

    if (editingCalloutId === c.id) {
      const input = document.createElement("input");
      input.type = "text";
      input.className = "review-inline-edit";
      input.maxLength = 240;
      input.value = c.text;
      input.dataset.calloutEdit = c.id;
      input.setAttribute("aria-label", `Edit callout #${num}`);
      const commitEdit = () => {
        const res = updateCalloutText(reviewState, c.id, input.value);
        editingCalloutId = null;
        renderReviewCalloutsList();
        syncCalloutOverlay();
        if (res) setReviewStatus(`Updated callout #${num}.`, false);
      };
      input.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          commitEdit();
        } else if (ev.key === "Escape") {
          ev.preventDefault();
          editingCalloutId = null;
          renderReviewCalloutsList();
        }
      });
      main.appendChild(input);

      const actions = document.createElement("div");
      actions.className = "review-row-actions";
      const saveBtn = document.createElement("button");
      saveBtn.type = "button";
      saveBtn.className = "review-btn review-btn-sm review-btn-accent";
      saveBtn.textContent = "Save";
      saveBtn.addEventListener("click", commitEdit);
      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "review-btn review-btn-sm";
      cancelBtn.textContent = "Cancel";
      cancelBtn.addEventListener("click", () => {
        editingCalloutId = null;
        renderReviewCalloutsList();
      });
      actions.append(saveBtn, cancelBtn);
      li.append(main, actions);
    } else {
      const focusBtn = document.createElement("button");
      focusBtn.type = "button";
      focusBtn.className = "review-row-trigger";
      focusBtn.textContent = c.text;
      focusBtn.title = c.text;
      focusBtn.addEventListener("click", () => focusCallout(c.id));
      main.appendChild(focusBtn);

      const meta = document.createElement("span");
      meta.className = "review-row-meta";
      meta.dataset.calloutStatus = c.id;
      if (!c.visible || !reviewState.showCallouts) {
        meta.textContent = "Hidden";
        meta.hidden = false;
      } else {
        meta.hidden = true;
      }
      main.appendChild(meta);

      const actions = document.createElement("div");
      actions.className = "review-row-actions";

      const editBtn = document.createElement("button");
      editBtn.type = "button";
      editBtn.className = "review-btn review-btn-sm";
      editBtn.textContent = "Edit";
      editBtn.addEventListener("click", () => {
        editingCalloutId = c.id;
        renderReviewCalloutsList();
        const inp = reviewCalloutsList.querySelector(`input[data-callout-edit="${c.id}"]`);
        if (inp && typeof inp.focus === "function") {
          inp.focus();
          if (typeof inp.select === "function") inp.select();
        }
      });

      const visBtn = document.createElement("button");
      visBtn.type = "button";
      visBtn.className = "review-btn review-btn-sm";
      visBtn.textContent = c.visible ? "Hide" : "Show";
      visBtn.setAttribute("aria-pressed", String(!c.visible));
      visBtn.addEventListener("click", () => {
        toggleCalloutVisibility(reviewState, c.id);
        renderReviewCalloutsList();
        syncCalloutOverlay();
        publishState();
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "review-btn review-btn-sm review-btn-danger";
      delBtn.textContent = "Delete";
      delBtn.addEventListener("click", () => {
        if (deleteCallout(reviewState, c.id)) {
          renderReviewCalloutsList();
          syncCalloutOverlay();
          publishState();
          setReviewStatus("Deleted callout.", false);
        }
      });

      actions.append(editBtn, visBtn, delBtn);
      li.append(main, actions);
    }
    frag.appendChild(li);
  }
  if (frag !== reviewCalloutsList) reviewCalloutsList.appendChild(frag);
}

function exportReviewJsonFile() {
  const jsonText = serializeReviewJson(reviewState, {
    modelName: viewerState.fileName || "",
  });
  const blob = new Blob([jsonText], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  const base = (viewerState.fileName || "cardis-review").replace(/\.[^.]+$/, "");
  a.download = `${base}.cardis-review.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  setReviewStatus(
    `Exported review JSON (${reviewState.views.length} views, ${reviewState.callouts.length} callouts).`,
    false,
  );
}

async function importReviewJsonFile(file) {
  if (!file) return;
  let text = "";
  try {
    text = await file.text();
  } catch {
    setReviewStatus("Could not read the selected review file.", true);
    return;
  }
  const parsed = parseReviewJson(text);
  if (!parsed.ok) {
    setReviewStatus(parsed.error, true);
    return;
  }
  applyImportedReview(reviewState, parsed);
  editingViewId = null;
  editingCalloutId = null;
  renderReviewViewsList();
  renderReviewCalloutsList();
  syncCalloutOverlay();
  publishState();
  setReviewStatus(
    `Imported ${reviewState.views.length} views and ${reviewState.callouts.length} callouts.`,
    false,
  );
}

if (reviewBtn && reviewPanel) {
  reviewBtn.addEventListener("click", () => {
    reviewState.open = !reviewState.open;
    reviewPanel.hidden = !reviewState.open;
    reviewBtn.setAttribute("aria-pressed", String(reviewState.open));
    if (!reviewState.open && reviewState.placingCallout) {
      setCalloutPlacementMode(false);
    }
    if (reviewState.open) {
      renderReviewViewsList();
      renderReviewCalloutsList();
      syncCalloutOverlay();
    }
    publishState();
  });
}

if (reviewSaveViewBtn) {
  const handleSaveView = () => {
    const rawName = reviewViewNameInput ? reviewViewNameInput.value : "";
    const created = createSavedView(reviewState, {
      name: rawName,
      ...currentReviewSnapshotPayload(),
    });
    if (!created) return;
    if (reviewViewNameInput) reviewViewNameInput.value = "";
    renderReviewViewsList();
    publishState();
    setReviewStatus(`Saved view "${created.name}".`, false);
  };
  reviewSaveViewBtn.addEventListener("click", handleSaveView);
  if (reviewViewNameInput) {
    reviewViewNameInput.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        handleSaveView();
      }
    });
  }
}

if (calloutPlaceBtn) {
  calloutPlaceBtn.addEventListener("click", () => {
    setCalloutPlacementMode(!reviewState.placingCallout);
  });
}

if (calloutShowAll) {
  calloutShowAll.addEventListener("change", () => {
    reviewState.showCallouts = Boolean(calloutShowAll.checked);
    renderReviewCalloutsList();
    syncCalloutOverlay();
    publishState();
  });
}

if (reviewExportBtn) {
  reviewExportBtn.addEventListener("click", exportReviewJsonFile);
}

if (reviewImportBtn && reviewImportInput) {
  reviewImportBtn.addEventListener("click", () => {
    reviewImportInput.value = "";
    reviewImportInput.click();
  });
  reviewImportInput.addEventListener("change", () => {
    const file = reviewImportInput.files && reviewImportInput.files[0];
    if (file) importReviewJsonFile(file);
  });
}

if (shareExportReviewBtn) {
  shareExportReviewBtn.addEventListener("click", () => {
    exportReviewJsonFile();
    closeModals();
  });
}

// Share view modal + Open from URL modal: build direct links and sanitized
// iframe embed snippets for URL-loaded models, samples, and S42 previews.
// Local files never leave the device and never produce a broken link.
var shareSource = null;
const shareBtn = document.getElementById("share-view");
const shareMsg = document.getElementById("share-msg");
const openUrlBtn = document.getElementById("open-url-button");
const urlModal = document.getElementById("url-modal");
const urlModalClose = document.getElementById("url-modal-close");
const urlModalCancel = document.getElementById("url-modal-cancel");
const urlModalLoad = document.getElementById("url-modal-load");
const urlModalInput = document.getElementById("url-modal-input");
const urlModalError = document.getElementById("url-modal-error");
const shareModal = document.getElementById("share-modal");
const shareModalClose = document.getElementById("share-modal-close");
const shareModalHosted = document.getElementById("share-modal-hosted");
const shareModalLocal = document.getElementById("share-modal-local");
const shareLocalClose = document.getElementById("share-local-close");
const shareOpenUrlBtn = document.getElementById("share-open-url-btn");
const shareLocalSaveBookmark = document.getElementById("share-local-save-bookmark");
const shareLocalCopyJson = document.getElementById("share-local-copy-json");
const shareLocalExportJson = document.getElementById("share-local-export-json");
const shareLocalStatus = document.getElementById("share-local-status");
const shareIncludeCamera = document.getElementById("share-include-camera");
const shareIncludeCut = document.getElementById("share-include-cut");
const shareCutHint = document.getElementById("share-cut-hint");
const shareIncludeDisplay = document.getElementById("share-include-display");
const shareDirectLink = document.getElementById("share-direct-link");
const shareEmbedCode = document.getElementById("share-embed-code");
const shareCopyLink = document.getElementById("share-copy-link");
const shareCopyEmbed = document.getElementById("share-copy-embed");
const shareModalStatus = document.getElementById("share-modal-status");

function isAnyModalOpen() {
  return overlayController.isAnyDialogOpen();
}

function closeModals({ restoreFocus = true } = {}) {
  overlayController.closeDialog("url", { restoreFocus });
  overlayController.closeDialog("share", { restoreFocus });
}
const SHARE_MSG_TIMEOUT_MS = 5000;
function clearShareMsg() {
  if (shareMsgTimer !== null) {
    clearTimeout(shareMsgTimer);
    shareMsgTimer = null;
  }
  if (els.shareMsg) {
    els.shareMsg.textContent = "";
    els.shareMsg.hidden = true;
  }
}
function sayShare(text, { autoDismiss = true } = {}) {
  if (!els.shareMsg) return;
  if (shareMsgTimer !== null) {
    clearTimeout(shareMsgTimer);
    shareMsgTimer = null;
  }
  els.shareMsg.textContent = text;
  els.shareMsg.hidden = false;
  if (text) announceViewerStatus(text);
  if (autoDismiss) {
    shareMsgTimer = setTimeout(() => {
      shareMsgTimer = null;
      if (els.shareMsg) {
        els.shareMsg.textContent = "";
        els.shareMsg.hidden = true;
      }
    }, SHARE_MSG_TIMEOUT_MS);
  }
}

function currentSectionState() {
  return sectionState;
}

function currentDisplayShareState() {
  return {
    backgroundPreset: displaySettings.backgroundPreset,
    customBackground: displaySettings.customBackground,
    themeName: getActiveThemeName(),
    lightingPreset: displaySettings.lightingPreset,
    showEdges,
    edgeColor: displaySettings.edgeColor,
    creaseAngleDeg: displaySettings.creaseAngleDeg,
    materialPreset,
  };
}

function refreshShareModalFields() {
  if (!shareSource || !shareDirectLink || !shareEmbedCode) return;
  const includeCamera = shareIncludeCamera ? shareIncludeCamera.checked : true;
  const includeCut = shareIncludeCut ? !shareIncludeCut.disabled && shareIncludeCut.checked : false;
  const includeDisplay = shareIncludeDisplay ? shareIncludeDisplay.checked : false;
  const pose = orbit.pose();
  const cut = currentSectionState();
  const display = currentDisplayShareState();
  const direct = buildDirectLink({
    pageUrl: location.href,
    shareSource,
    pose,
    cut,
    projection: projectionMode,
    display,
    includeCamera,
    includeCut,
    includeDisplay,
  });
  const embedUrl = buildEmbedUrl({
    pageUrl: location.href,
    shareSource,
    pose,
    cut,
    projection: projectionMode,
    display,
    includeCamera,
    includeCut,
    includeDisplay,
  });
  shareDirectLink.value = direct;
  shareEmbedCode.value = buildEmbedSnippet(embedUrl);
}

function clearUrlModalError() {
  if (urlModalError) {
    urlModalError.textContent = "";
    urlModalError.hidden = true;
  }
  if (urlModalInput) {
    urlModalInput.removeAttribute("aria-invalid");
    urlModalInput.removeAttribute("aria-describedby");
  }
}

function showUrlModalError(message) {
  if (urlModalError) {
    urlModalError.textContent = message;
    urlModalError.hidden = false;
  }
  if (urlModalInput) {
    urlModalInput.setAttribute("aria-invalid", "true");
    if (urlModalError && urlModalError.id) {
      urlModalInput.setAttribute("aria-describedby", urlModalError.id);
    }
    if (typeof urlModalInput.focus === "function") {
      urlModalInput.focus();
    }
  }
}

let pendingUrlPrefill = null;

if (urlModal) {
  overlayController.registerDialog("url", {
    element: urlModal,
    defaultTrigger: openUrlBtn,
    getInitialFocus: () => urlModalInput || urlModalClose,
    onBeforeOpen: () => {
      clearUrlModalError();
      if (!urlModalInput) return;
      if (pendingUrlPrefill) {
        urlModalInput.value = pendingUrlPrefill;
      } else if (!urlModalInput.value && shareSource?.models?.length) {
        urlModalInput.value = shareSource.models.join("\n");
      }
    },
  });
}

if (shareModal) {
  overlayController.registerDialog("share", {
    element: shareModal,
    defaultTrigger: shareBtn,
    getInitialFocus: () =>
      (shareSource ? shareDirectLink : shareLocalSaveBookmark || shareOpenUrlBtn) || shareModalClose,
    onBeforeOpen: () => {
      if (shareModalStatus) {
        shareModalStatus.textContent = "";
        shareModalStatus.hidden = true;
      }
      if (shareLocalStatus) {
        shareLocalStatus.textContent = "";
        shareLocalStatus.hidden = true;
      }
      if (shareSource) {
        if (shareModalHosted) shareModalHosted.hidden = false;
        if (shareModalLocal) shareModalLocal.hidden = true;
        if (shareIncludeCut) {
        const sectionToggleActive = !sectionBtn || sectionBtn.getAttribute("aria-pressed") === "true";
        const hasActiveCut = sectionToggleActive && Boolean(encodeSectionCut(sectionState));
        shareIncludeCut.disabled = !hasActiveCut;
        shareIncludeCut.checked = hasActiveCut;
        const cutLabel = shareIncludeCut.closest ? shareIncludeCut.closest(".share-check") : null;
        if (cutLabel) cutLabel.classList.toggle("is-disabled", !hasActiveCut);
        if (shareCutHint) {
          shareCutHint.hidden = hasActiveCut;
          if (hasActiveCut) {
            shareIncludeCut.removeAttribute("aria-describedby");
          } else {
            shareIncludeCut.setAttribute("aria-describedby", shareCutHint.id);
          }
        }
      }
        refreshShareModalFields();
      } else {
        if (shareModalHosted) shareModalHosted.hidden = true;
        if (shareModalLocal) shareModalLocal.hidden = false;
      }
    },
  });
}

function openUrlModal(triggerEl = openUrlBtn, { prefillText = null } = {}) {
  if (!urlModal) return;
  pendingUrlPrefill = prefillText;
  overlayController.openDialog("url", triggerEl || openUrlBtn);
}

function openShareModal(triggerEl = shareBtn) {
  if (!shareModal) return;
  overlayController.openDialog("share", triggerEl || shareBtn);
}

async function copyFieldText(inputEl, statusText) {
  if (!inputEl) return;
  const text = inputEl.value || "";
  if (!text) return;
  let copied = false;
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(text);
      copied = true;
    } catch {
      copied = false;
    }
  }
  if (!copied) {
    try {
      if (typeof inputEl.select === "function") inputEl.select();
      copied = Boolean(document.execCommand && document.execCommand("copy"));
    } catch {
      copied = false;
    }
  }
  const message = copied ? statusText : "Select and copy the text above.";
  if (shareModalStatus) {
    shareModalStatus.textContent = message;
    shareModalStatus.hidden = false;
  }
  if (message) announceViewerStatus(message);
}

function applySharedView() {
  const { pose, projection, cut } = parseSharedViewParams(
    window.location?.hash || "",
    window.location?.search || "",
  );
  if (shareSource && pose) {
    orbit.setPose(pose);
    syncOrientationControls();
  }
  if (shareSource && projection) {
    setProjection(projection);
  }
  if (shareSource && cut && sectionBtn) {
    applyDecodedCut(sectionState, cut);
    applySection();
  }
  if (shareSource) {
    const hashState = parseViewerHash(window.location?.hash || "");
    const q = new URLSearchParams(window.location?.search || "");
    const parsedDisplay = parseDisplayParams({
      bg: hashState.bg || q.get("bg"),
      edges: hashState.edges || q.get("edges"),
      mat: hashState.mat || q.get("mat"),
      light: hashState.light || q.get("light"),
    });
    let displayUpdated = false;
    if (parsedDisplay.hasBg && !parsedDisplay.transparent) {
      displaySettings = {
        ...displaySettings,
        backgroundPreset: parsedDisplay.bgPreset,
        customBackground:
          parsedDisplay.bgPreset === "custom" && parsedDisplay.bgColor
            ? parsedDisplay.bgColor
            : displaySettings.customBackground,
      };
      applyBackground();
      displayUpdated = true;
    }
    if (parsedDisplay.hasLight) {
      displaySettings = {
        ...displaySettings,
        lightingPreset: parsedDisplay.lightingPreset,
      };
      applyLighting();
      displayUpdated = true;
    }
    if (parsedDisplay.hasMat) {
      applyMaterialPreset(parsedDisplay.materialPreset);
      if (els.materialBtn) {
        els.materialBtn.setAttribute("aria-pressed", materialPreset === "native" ? "true" : "false");
      }
    }
    if (parsedDisplay.hasEdges) {
      showEdges = parsedDisplay.showEdges;
      refreshEdgesVisibility();
      assemblyScene.setEdges(showEdges);
      refreshToggles(viewerState.curveCount);
      if (parsedDisplay.showEdges) {
        displaySettings = {
          ...displaySettings,
          edgeColor: parsedDisplay.edgeColor,
          creaseAngleDeg: parsedDisplay.creaseAngleDeg,
        };
        applyEdgeColor();
        rebuildPartEdges(parsedDisplay.creaseAngleDeg);
        assemblyScene.setEdgeAngle(parsedDisplay.creaseAngleDeg);
        displayUpdated = true;
      }
      requestRender();
      publishState();
    }
    if (displayUpdated) {
      syncDisplayControls();
    }
  }
}

if (openUrlBtn) {
  openUrlBtn.addEventListener("click", () => openUrlModal(openUrlBtn));
}
if (urlModalClose) {
  urlModalClose.addEventListener("click", () => overlayController.closeDialog("url"));
}
if (urlModalCancel) {
  urlModalCancel.addEventListener("click", () => overlayController.closeDialog("url"));
}
if (urlModalInput) {
  urlModalInput.addEventListener("input", clearUrlModalError);
}
if (urlModalLoad) {
  urlModalLoad.addEventListener("click", async () => {
    const rawValue = String(urlModalInput?.value || "");
    let validatedUrls;
    try {
      validatedUrls = parseUrlList(rawValue);
    } catch (err) {
      const msg = (err && err.detail) || (err && err.message) || "Please enter at least one HTTPS URL.";
      showUrlModalError(msg);
      return;
    }
    clearUrlModalError();
    lastSubmittedUrlInput = rawValue.trim() || validatedUrls.join("\n");
    const postSubmitFocus =
      els.canvas && !els.canvas.hidden && typeof els.canvas.focus === "function"
        ? els.canvas
        : openUrlBtn;
    overlayController.closeDialog("url", { restoreFocus: false });
    postSubmitFocus?.focus?.();
    const loaded = await loadFromUrls(validatedUrls, { updateHash: true, preserveActiveScene: true });
    if (
      loaded &&
      els.canvas &&
      !els.canvas.hidden &&
      typeof els.canvas.focus === "function" &&
      (!document.activeElement || document.activeElement === document.body || document.activeElement === openUrlBtn)
    ) {
      els.canvas.focus();
    } else if (
      !loaded &&
      (!els.canvas || els.canvas.hidden) &&
      (!document.activeElement || document.activeElement === document.body || document.activeElement === els.canvas) &&
      openUrlBtn &&
      typeof openUrlBtn.focus === "function"
    ) {
      openUrlBtn.focus();
    }
  });
}

if (shareBtn) {
  shareBtn.addEventListener("click", () => {
    if (shareModal) {
      openShareModal(shareBtn);
      return;
    }
    if (!shareSource && shareMsg) {
      sayShare("Links work for the sample parts and the submarine. Your own files stay on your device, so they have no link.");
    }
  });
}
if (shareModalClose) {
  shareModalClose.addEventListener("click", () => overlayController.closeDialog("share"));
}
if (shareLocalClose) {
  shareLocalClose.addEventListener("click", () => overlayController.closeDialog("share"));
}
if (shareOpenUrlBtn) {
  shareOpenUrlBtn.addEventListener("click", () => openUrlModal(shareBtn));
}
if (shareIncludeCamera) {
  shareIncludeCamera.addEventListener("change", refreshShareModalFields);
}
if (shareIncludeCut) {
  shareIncludeCut.addEventListener("change", refreshShareModalFields);
}
if (shareIncludeDisplay) {
  shareIncludeDisplay.addEventListener("change", refreshShareModalFields);
}
if (shareCopyLink) {
  shareCopyLink.addEventListener("click", () => copyFieldText(shareDirectLink, "Direct link copied."));
}
if (shareCopyEmbed) {
  shareCopyEmbed.addEventListener("click", () => copyFieldText(shareEmbedCode, "Embed snippet copied."));
}

/* ---- Named camera bookmarks (Saved views panel + offline JSON) ------ */
const savedViewsPanel = document.getElementById("saved-views-panel");
const savedViewsToggle = document.getElementById("saved-views-toggle");
const savedViewsBody = document.getElementById("saved-views-body");
const saveViewForm = document.getElementById("save-view-form");
const saveViewNameInput = document.getElementById("save-view-name");
const savedViewsError = document.getElementById("saved-views-error");
const savedViewsStatus = document.getElementById("saved-views-status");
const savedViewsList = document.getElementById("saved-views-list");
const savedViewsEmpty = document.getElementById("saved-views-empty");
const savedViewsCopyJsonBtn = document.getElementById("saved-views-copy-json");
const savedViewsPasteJsonBtn = document.getElementById("saved-views-paste-json");
const savedViewsExportJsonBtn = document.getElementById("saved-views-export-json");
const savedViewsImportJsonBtn = document.getElementById("saved-views-import-json");
const savedViewsFileInput = document.getElementById("saved-views-file-input");
const savedViewsPasteBox = document.getElementById("saved-views-paste-box");
const savedViewsPasteInput = document.getElementById("saved-views-paste-input");
const savedViewsPasteApplyBtn = document.getElementById("saved-views-paste-apply");
const savedViewsPasteCancelBtn = document.getElementById("saved-views-paste-cancel");

let currentModelFingerprint = null;
let currentModelDisplayName = "";
let savedBookmarks = [];
let activeBookmarkId = null;
let editingBookmarkId = null;

function clearSavedViewsMessages() {
  if (savedViewsError) {
    savedViewsError.textContent = "";
    savedViewsError.hidden = true;
  }
  if (savedViewsStatus) {
    savedViewsStatus.textContent = "";
    savedViewsStatus.hidden = true;
    savedViewsStatus.classList.remove("is-warning");
  }
}

function showSavedViewsError(msg) {
  if (savedViewsStatus) {
    savedViewsStatus.textContent = "";
    savedViewsStatus.hidden = true;
    savedViewsStatus.classList.remove("is-warning");
  }
  if (savedViewsError) {
    savedViewsError.textContent = msg;
    savedViewsError.hidden = !msg;
  }
}

function showSavedViewsStatus(msg, { warning = false } = {}) {
  if (savedViewsError) {
    savedViewsError.textContent = "";
    savedViewsError.hidden = true;
  }
  if (savedViewsStatus) {
    savedViewsStatus.textContent = msg;
    savedViewsStatus.hidden = !msg;
    savedViewsStatus.classList.toggle("is-warning", Boolean(warning));
  }
}

function resetSavedViewsPanel() {
  currentModelFingerprint = null;
  currentModelDisplayName = "";
  savedBookmarks = [];
  activeBookmarkId = null;
  editingBookmarkId = null;
  clearSavedViewsMessages();
  if (saveViewNameInput) saveViewNameInput.value = "";
  if (savedViewsPasteBox) savedViewsPasteBox.hidden = true;
  if (savedViewsPasteInput) savedViewsPasteInput.value = "";
  if (savedViewsList) savedViewsList.innerHTML = "";
  if (savedViewsEmpty) savedViewsEmpty.hidden = false;
  if (savedViewsPanel) savedViewsPanel.hidden = true;
}

function activateSavedViewsForModel(info) {
  currentModelFingerprint = buildModelFingerprint(info);
  currentModelDisplayName = String(info.rootName || info.fileName || "model");
  savedBookmarks = loadModelBookmarks(safeLocalStorage(), currentModelFingerprint);
  activeBookmarkId = null;
  editingBookmarkId = null;
  clearSavedViewsMessages();
  if (savedViewsPasteBox) savedViewsPasteBox.hidden = true;
  if (savedViewsPanel) savedViewsPanel.hidden = false;
  renderSavedViewsList();
}

function expandSavedViewsPanel({ focusInput = false, scroll = false } = {}) {
  if (!savedViewsPanel || savedViewsPanel.hidden) return;
  if (savedViewsToggle && savedViewsBody) {
    savedViewsToggle.setAttribute("aria-expanded", "true");
    savedViewsBody.hidden = false;
  }
  if (scroll && typeof savedViewsPanel.scrollIntoView === "function") {
    savedViewsPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  if (focusInput && saveViewNameInput && typeof saveViewNameInput.focus === "function") {
    saveViewNameInput.focus();
  }
}

function toggleSavedViewsPanel() {
  if (!savedViewsPanel || savedViewsPanel.hidden || !savedViewsToggle || !savedViewsBody) return;
  const expanded = savedViewsToggle.getAttribute("aria-expanded") === "true";
  if (expanded) {
    savedViewsToggle.setAttribute("aria-expanded", "false");
    savedViewsBody.hidden = true;
  } else {
    expandSavedViewsPanel({ focusInput: true, scroll: true });
  }
}

function captureCurrentViewState(name) {
  const hiddenParts = [];
  let explodedScale = 0;
  let ghostedTargetId = null;
  if (viewerState.mode === "assembly" && assemblyScene) {
    explodedScale = Number(assemblyScene.explodedScale) || 0;
    ghostedTargetId = typeof assemblyScene.getGhostedTargetId === "function"
      ? assemblyScene.getGhostedTargetId()
      : null;
    if (assemblyScene.instances) {
      for (const inst of assemblyScene.instances.values()) {
        if (inst && inst.userData && inst.userData.isPlacedSpatial && !inst.visible) {
          hiddenParts.push(inst.name);
        }
      }
      hiddenParts.sort();
    }
  }
  const sectionSnapshot = {
    open: Boolean(sectionState.open),
    showPlanes: Boolean(sectionState.showPlanes),
    axes: {
      x: { ...sectionState.axes.x },
      y: { ...sectionState.axes.y },
      z: { ...sectionState.axes.z },
    },
  };
  return createViewState({
    name: name || `View ${savedBookmarks.length + 1}`,
    pose: orbit.pose(),
    projection: projectionMode,
    section: sectionSnapshot,
    assembly: {
      explodedScale,
      hiddenParts,
      ghostedTargetId,
    },
  });
}

function applyViewState(rawView, { announce = true } = {}) {
  const validated = validateViewState(rawView);
  if (!validated.ok) {
    showSavedViewsError(validated.error);
    return { ok: false, error: validated.error, unknownParts: [] };
  }
  const view = validated.value;

  // 1. Camera pose & projection
  orbit.setPose(view.camera);
  setProjection(view.projection);

  // 2. Section planes
  sectionState.open = view.section.open;
  sectionState.showPlanes = view.section.showPlanes;
  for (const axis of SECTION_AXES) {
    sectionState.axes[axis] = { ...view.section.axes[axis] };
  }
  applySection();

  // 3. Assembly explode, visibility, and ghosting (ignoring unknown parts gracefully)
  const unknownParts = [];
  if (viewerState.mode === "assembly" && assemblyScene && assemblyUI) {
    if (typeof assemblyUI.setExplodedScale === "function") {
      assemblyUI.setExplodedScale(view.assembly.explodedScale);
    } else if (typeof assemblyScene.setExplodedScale === "function") {
      assemblyScene.setExplodedScale(view.assembly.explodedScale);
    }

    if (typeof assemblyUI.showAll === "function") {
      assemblyUI.showAll();
    } else if (typeof assemblyScene.setAllVisibility === "function") {
      assemblyScene.clearIsolation();
      assemblyScene.setAllVisibility(true);
    }

    for (const partId of view.assembly.hiddenParts) {
      if (assemblyScene.getInstance(partId)) {
        if (typeof assemblyUI.setInstanceVisibility === "function") {
          assemblyUI.setInstanceVisibility(partId, false);
        } else {
          assemblyScene.setInstanceVisibility(partId, false);
        }
      } else {
        unknownParts.push(partId);
      }
    }

    if (typeof assemblyUI.toggleGhostOthers === "function") {
      assemblyUI.toggleGhostOthers(false);
    } else if (typeof assemblyScene.clearGhosting === "function") {
      assemblyScene.clearGhosting();
    }
    if (view.assembly.ghostedTargetId) {
      if (assemblyScene.getInstance(view.assembly.ghostedTargetId)) {
        if (typeof assemblyUI.selectInstance === "function") {
          assemblyUI.selectInstance(view.assembly.ghostedTargetId);
        }
        if (typeof assemblyUI.toggleGhostOthers === "function") {
          assemblyUI.toggleGhostOthers(true);
        } else if (typeof assemblyScene.ghostOthers === "function") {
          assemblyScene.ghostOthers(view.assembly.ghostedTargetId, true);
        }
      } else if (!unknownParts.includes(view.assembly.ghostedTargetId)) {
        unknownParts.push(view.assembly.ghostedTargetId);
      }
    }
  } else {
    for (const partId of view.assembly.hiddenParts) unknownParts.push(partId);
    if (view.assembly.ghostedTargetId && !unknownParts.includes(view.assembly.ghostedTargetId)) {
      unknownParts.push(view.assembly.ghostedTargetId);
    }
  }

  requestRender();
  publishState();

  activeBookmarkId = savedBookmarks.some((b) => b.id === view.id) ? view.id : null;
  renderSavedViewsList();

  if (announce) {
    if (unknownParts.length === 1) {
      showSavedViewsStatus(`Restored view "${view.name}" (1 unknown part ignored).`, { warning: true });
    } else if (unknownParts.length > 1) {
      showSavedViewsStatus(`Restored view "${view.name}" (${unknownParts.length} unknown parts ignored).`, { warning: true });
    } else {
      showSavedViewsStatus(`Restored view "${view.name}".`);
    }
  }
  return { ok: true, view, unknownParts };
}

function persistBookmarks(nextList) {
  const res = saveModelBookmarks(safeLocalStorage(), currentModelFingerprint, nextList);
  if (!res.ok) {
    showSavedViewsError(res.error);
    return false;
  }
  savedBookmarks = res.bookmarks;
  return true;
}

function makeIconSvg(kind) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("fill", "currentColor");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  if (kind === "update") {
    path.setAttribute("fill-rule", "evenodd");
    path.setAttribute("clip-rule", "evenodd");
    path.setAttribute("d", "M4 2a1 1 0 011 1v2.101a7.002 7.002 0 0111.601 2.566 1 1 0 11-1.885.666A5.002 5.002 0 005.999 7H9a1 1 0 010 2H4a1 1 0 01-1-1V3a1 1 0 011-1zm.008 9.057a1 1 0 011.276.61A5.002 5.002 0 0014.001 13H11a1 1 0 110-2h5a1 1 0 011 1v5a1 1 0 11-2 0v-2.101a7.002 7.002 0 01-11.601-2.566 1 1 0 01.61-1.276z");
  } else if (kind === "rename") {
    path.setAttribute("d", "M13.586 3.586a2 2 0 112.828 2.828l-.793.793-2.828-2.828.793-.793zM11.379 5.793L3 14.172V17h2.828l8.38-8.379-2.83-2.828z");
  } else {
    path.setAttribute("fill-rule", "evenodd");
    path.setAttribute("clip-rule", "evenodd");
    path.setAttribute("d", "M9 2a1 1 0 00-.894.553L7.382 4H4a1 1 0 000 2v10a2 2 0 002 2h8a2 2 0 002-2V6a1 1 0 100-2h-3.382l-.724-1.447A1 1 0 0011 2H9zM7 8a1 1 0 012 0v6a1 1 0 11-2 0V8zm5-1a1 1 0 00-1 1v6a1 1 0 102 0V8a1 1 0 00-1-1z");
  }
  svg.appendChild(path);
  return svg;
}

function renderSavedViewsList() {
  if (!savedViewsList) return;
  savedViewsList.innerHTML = "";
  if (savedViewsEmpty) {
    savedViewsEmpty.hidden = savedBookmarks.length > 0;
  }
  for (const bm of savedBookmarks) {
    const li = document.createElement("li");
    li.className = "saved-view-row" + (bm.id === activeBookmarkId ? " is-active" : "");
    li.dataset.viewId = bm.id;

    if (editingBookmarkId === bm.id) {
      const form = document.createElement("form");
      form.className = "saved-view-rename-form";
      const input = document.createElement("input");
      input.type = "text";
      input.className = "saved-view-rename-input";
      input.maxLength = 80;
      input.value = bm.name;
      input.setAttribute("aria-label", `Rename ${bm.name}`);

      const saveBtn = document.createElement("button");
      saveBtn.type = "submit";
      saveBtn.className = "saved-views-foot-btn";
      saveBtn.textContent = "Save";
      saveBtn.setAttribute("aria-label", "Save name");

      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "saved-views-foot-btn";
      cancelBtn.textContent = "×";
      cancelBtn.setAttribute("aria-label", "Cancel rename");
      cancelBtn.addEventListener("click", () => {
        editingBookmarkId = null;
        renderSavedViewsList();
      });

      form.addEventListener("submit", (ev) => {
        ev.preventDefault();
        const res = renameBookmark(savedBookmarks, bm.id, input.value);
        if (!res.ok) {
          showSavedViewsError(res.error);
          return;
        }
        if (persistBookmarks(res.bookmarks)) {
          editingBookmarkId = null;
          renderSavedViewsList();
          showSavedViewsStatus(`Renamed view to "${input.value.trim()}".`);
        }
      });
      input.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape") {
          ev.preventDefault();
          ev.stopPropagation();
          editingBookmarkId = null;
          renderSavedViewsList();
        }
      });

      form.append(input, saveBtn, cancelBtn);
      li.appendChild(form);
      savedViewsList.appendChild(li);
      queueMicrotask(() => {
        input.focus();
        input.select();
      });
      continue;
    }

    const applyBtn = document.createElement("button");
    applyBtn.type = "button";
    applyBtn.className = "saved-view-apply";
    const nameEl = document.createElement("span");
    nameEl.className = "saved-view-name";
    nameEl.textContent = bm.name;
    const metaEl = document.createElement("span");
    metaEl.className = "saved-view-meta";
    metaEl.textContent = formatBookmarkMeta(bm);
    applyBtn.append(nameEl, metaEl);
    applyBtn.addEventListener("click", () => {
      applyViewState(bm);
    });

    const actions = document.createElement("div");
    actions.className = "saved-view-actions";

    const updateBtn = document.createElement("button");
    updateBtn.type = "button";
    updateBtn.className = "saved-view-icon-btn";
    updateBtn.title = "Update with current view";
    updateBtn.setAttribute("aria-label", `Update ${bm.name} with current view`);
    updateBtn.appendChild(makeIconSvg("update"));
    updateBtn.addEventListener("click", () => {
      const captured = captureCurrentViewState(bm.name);
      if (!captured.ok) {
        showSavedViewsError(captured.error);
        return;
      }
      const res = overwriteBookmark(savedBookmarks, bm.id, captured.value);
      if (!res.ok) {
        showSavedViewsError(res.error);
        return;
      }
      if (persistBookmarks(res.bookmarks)) {
        activeBookmarkId = bm.id;
        renderSavedViewsList();
        showSavedViewsStatus(`Updated view "${bm.name}".`);
      }
    });

    const renameBtn = document.createElement("button");
    renameBtn.type = "button";
    renameBtn.className = "saved-view-icon-btn";
    renameBtn.title = "Rename view";
    renameBtn.setAttribute("aria-label", `Rename ${bm.name}`);
    renameBtn.appendChild(makeIconSvg("rename"));
    renameBtn.addEventListener("click", () => {
      editingBookmarkId = bm.id;
      renderSavedViewsList();
    });

    const deleteBtn = document.createElement("button");
    deleteBtn.type = "button";
    deleteBtn.className = "saved-view-icon-btn is-danger";
    deleteBtn.title = "Delete view";
    deleteBtn.setAttribute("aria-label", `Delete ${bm.name}`);
    deleteBtn.appendChild(makeIconSvg("delete"));
    deleteBtn.addEventListener("click", () => {
      const res = deleteBookmark(savedBookmarks, bm.id);
      if (!res.ok) return;
      if (persistBookmarks(res.bookmarks)) {
        if (activeBookmarkId === bm.id) activeBookmarkId = null;
        renderSavedViewsList();
        showSavedViewsStatus(`Deleted view "${bm.name}".`);
      }
    });

    actions.append(updateBtn, renameBtn, deleteBtn);
    li.append(applyBtn, actions);
    savedViewsList.appendChild(li);
  }
}

function buildViewStateExportJson({ singleCurrent = false } = {}) {
  const modelMeta = {
    name: currentModelDisplayName || viewerState.fileName || "model",
    fingerprint: currentModelFingerprint || undefined,
  };
  if (singleCurrent || savedBookmarks.length === 0) {
    const captured = captureCurrentViewState(currentModelDisplayName ? `${currentModelDisplayName} view` : "Saved view");
    if (!captured.ok) return { ok: false, error: captured.error };
    return { ok: true, count: 1, isSet: false, json: serializeSingleView(captured.value, modelMeta) };
  }
  return {
    ok: true,
    count: savedBookmarks.length,
    isSet: true,
    json: serializeBookmarkSet(savedBookmarks, modelMeta),
  };
}

async function copyTextToClipboard(text) {
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      /* fall back to execCommand */
    }
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = Boolean(document.execCommand && document.execCommand("copy"));
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

function downloadJsonFile(jsonText, suffix = "views") {
  const base = String(currentModelDisplayName || "cardis-model")
    .replace(/\.[^.]+$/, "")
    .replace(/[^a-z0-9._-]+/gi, "-")
    .replace(/^-+|-+$/g, "") || "cardis-model";
  const filename = `${base}-${suffix}.json`;
  const blob = new Blob([jsonText], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function importViewStateJsonText(text) {
  const parsed = parseViewStateJson(text);
  if (!parsed.ok) {
    showSavedViewsError(parsed.error);
    return false;
  }
  const merged = mergeImportedBookmarks(savedBookmarks, parsed.views);
  if (!merged.ok) {
    showSavedViewsError(merged.error || "Could not import views.");
    return false;
  }
  if (!persistBookmarks(merged.bookmarks)) {
    return false;
  }
  const firstAdded = merged.bookmarks[merged.bookmarks.length - merged.addedCount];
  const applied = firstAdded ? applyViewState(firstAdded, { announce: false }) : { ok: true, unknownParts: [] };
  renderSavedViewsList();

  const unknownCount = applied.unknownParts ? applied.unknownParts.length : 0;
  if (unknownCount > 0) {
    if (merged.addedCount === 1 && unknownCount === 1) {
      showSavedViewsStatus("Imported 1 view (1 unknown part ignored).", { warning: true });
    } else {
      showSavedViewsStatus(`Imported ${merged.addedCount} views (${unknownCount} unknown parts ignored).`, { warning: true });
    }
  } else if (merged.addedCount === 1) {
    showSavedViewsStatus("Imported 1 view and applied it.");
  } else {
    showSavedViewsStatus(`Imported ${merged.addedCount} views and applied "${firstAdded.name}".`);
  }
  return true;
}

if (els.saveViewBtn) {
  els.saveViewBtn.addEventListener("click", () => {
    expandSavedViewsPanel({ focusInput: true, scroll: true });
  });
}

if (saveViewForm) {
  saveViewForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (viewerState.status !== "loaded" || !currentModelFingerprint) return;
    const rawName = saveViewNameInput ? saveViewNameInput.value : "";
    const captured = captureCurrentViewState(rawName);
    if (!captured.ok) {
      showSavedViewsError(captured.error);
      return;
    }
    const added = addBookmark(savedBookmarks, captured.value);
    if (!added.ok) {
      showSavedViewsError(added.error);
      return;
    }
    if (persistBookmarks(added.bookmarks)) {
      activeBookmarkId = added.bookmark.id;
      if (saveViewNameInput) saveViewNameInput.value = "";
      renderSavedViewsList();
      showSavedViewsStatus(`Saved view "${added.bookmark.name}".`);
    }
  });
}

if (savedViewsCopyJsonBtn) {
  savedViewsCopyJsonBtn.addEventListener("click", async () => {
    if (viewerState.status !== "loaded") return;
    const out = buildViewStateExportJson({ singleCurrent: false });
    if (!out.ok) {
      showSavedViewsError(out.error);
      return;
    }
    const copied = await copyTextToClipboard(out.json);
    if (copied) {
      showSavedViewsStatus(out.isSet ? `${out.count} saved views copied as JSON.` : "View JSON copied to clipboard.");
    } else {
      showSavedViewsError("Could not copy JSON to clipboard; use Export JSON instead.");
    }
  });
}

if (savedViewsExportJsonBtn) {
  savedViewsExportJsonBtn.addEventListener("click", () => {
    if (viewerState.status !== "loaded") return;
    const out = buildViewStateExportJson({ singleCurrent: false });
    if (!out.ok) {
      showSavedViewsError(out.error);
      return;
    }
    downloadJsonFile(out.json, out.isSet ? "views" : "view");
    showSavedViewsStatus(out.isSet ? `Exported ${out.count} saved views as JSON.` : "View JSON exported.");
  });
}

if (savedViewsImportJsonBtn && savedViewsFileInput) {
  savedViewsImportJsonBtn.addEventListener("click", () => {
    savedViewsFileInput.value = "";
    savedViewsFileInput.click();
  });
  savedViewsFileInput.addEventListener("change", async () => {
    const file = savedViewsFileInput.files && savedViewsFileInput.files[0];
    if (!file) return;
    try {
      const text = await file.text();
      importViewStateJsonText(text);
    } catch {
      showSavedViewsError("Invalid JSON syntax.");
    }
  });
}

if (savedViewsPasteJsonBtn) {
  savedViewsPasteJsonBtn.addEventListener("click", async () => {
    if (viewerState.status !== "loaded") return;
    let clipText = "";
    if (navigator.clipboard && typeof navigator.clipboard.readText === "function") {
      try {
        clipText = await navigator.clipboard.readText();
      } catch {
        clipText = "";
      }
    }
    if (clipText && clipText.trim()) {
      const ok = importViewStateJsonText(clipText);
      if (ok) {
        if (savedViewsPasteBox) savedViewsPasteBox.hidden = true;
        return;
      }
    }
    if (savedViewsPasteBox) {
      savedViewsPasteBox.hidden = false;
      if (savedViewsPasteInput) {
        if (clipText && clipText.trim()) savedViewsPasteInput.value = clipText;
        savedViewsPasteInput.focus();
      }
      if (!clipText || !clipText.trim()) {
        showSavedViewsStatus("Clipboard read unavailable. Paste JSON below.");
      }
    }
  });
}

if (savedViewsPasteApplyBtn && savedViewsPasteInput) {
  savedViewsPasteApplyBtn.addEventListener("click", () => {
    const ok = importViewStateJsonText(savedViewsPasteInput.value);
    if (ok && savedViewsPasteBox) {
      savedViewsPasteInput.value = "";
      savedViewsPasteBox.hidden = true;
    }
  });
}

if (savedViewsPasteCancelBtn && savedViewsPasteBox) {
  savedViewsPasteCancelBtn.addEventListener("click", () => {
    savedViewsPasteBox.hidden = true;
    clearSavedViewsMessages();
  });
}

if (shareLocalSaveBookmark) {
  shareLocalSaveBookmark.addEventListener("click", () => {
    closeModals({ restoreFocus: false });
    expandSavedViewsPanel({ focusInput: true, scroll: true });
  });
}

if (shareLocalCopyJson) {
  shareLocalCopyJson.addEventListener("click", async () => {
    const out = buildViewStateExportJson({ singleCurrent: true });
    if (!out.ok) return;
    const copied = await copyTextToClipboard(out.json);
    if (shareLocalStatus) {
      shareLocalStatus.textContent = copied
        ? "View JSON copied to clipboard."
        : "Could not copy JSON to clipboard; use Export JSON instead.";
      shareLocalStatus.hidden = false;
    }
  });
}

if (shareLocalExportJson) {
  shareLocalExportJson.addEventListener("click", () => {
    const out = buildViewStateExportJson({ singleCurrent: true });
    if (!out.ok) return;
    downloadJsonFile(out.json, "view");
    if (shareLocalStatus) {
      shareLocalStatus.textContent = "View JSON exported.";
      shareLocalStatus.hidden = false;
    }
  });
}

// Keyboard: F fit, 1-7 views, O projection, W wireframe, E edges, A axes, S section, M measure, ? the list.
// Configurable via #shortcut-mode (on / focus / off, persisted in localStorage) with
// Alt+Shift+<key> fallback when single-character shortcuts are disabled.
const keysBtn = document.getElementById("keys-toggle");
const keysHelp = document.getElementById("keys-help");
const shortcutModeSelect = document.getElementById("shortcut-mode");
const navStyleSelect = document.getElementById("nav-style");
const sceneHintEl = document.getElementById("scene-hint");
const keysMouseSummaryEl = document.getElementById("keys-mouse-summary");
const stageEl = els.canvas ? els.canvas.closest(".stage") : null;
let shortcutMode = loadShortcutMode();
if (shortcutModeSelect) {
  shortcutModeSelect.value = shortcutMode;
  shortcutModeSelect.addEventListener("change", () => {
    shortcutMode = saveShortcutMode(shortcutModeSelect.value);
  });
}

const NAVIGATION_HINTS = {
  cardis: {
    scene:
      "drag or arrow keys to orbit · right/middle/Shift-drag to pan · wheel, pinch, or +/- to zoom (Shift for finer steps)",
    summary:
      "Mouse: drag to orbit, right-drag / middle-drag / Shift+drag to pan, wheel to zoom. Touch: one finger orbits, two fingers pan and pinch to zoom, and a tap on a part of an assembly selects it.",
  },
  catia: {
    scene:
      "CATIA V5: middle-drag to pan · middle+left or middle+right drag to orbit · wheel or middle-hold+click drag to zoom",
    summary:
      "Mouse (CATIA V5): middle-drag to pan, middle+left or middle+right drag to orbit, wheel / Ctrl+middle-drag / middle-hold+click drag to zoom. Touch: one finger orbits, two fingers pan and pinch to zoom, and a tap on a part of an assembly selects it.",
  },
  solidworks: {
    scene:
      "SolidWorks: middle-drag to orbit · Ctrl+middle-drag to pan · wheel or Shift+middle-drag to zoom",
    summary:
      "Mouse (SolidWorks): middle-drag to orbit, Ctrl+middle-drag to pan, wheel or Shift+middle-drag to zoom. Touch: one finger orbits, two fingers pan and pinch to zoom, and a tap on a part of an assembly selects it.",
  },
  unigraphics: {
    scene:
      "Unigraphics (NX): middle-drag to orbit · Shift+middle or middle+right drag to pan · wheel, Ctrl+middle, or middle+left drag to zoom",
    summary:
      "Mouse (Unigraphics / NX): middle-drag to orbit, Shift+middle-drag or middle+right drag to pan, wheel / Ctrl+middle-drag / middle+left drag to zoom. Touch: one finger orbits, two fingers pan and pinch to zoom, and a tap on a part of an assembly selects it.",
  },
  proengineer: {
    scene:
      "Pro/Engineer (Creo): middle-drag to orbit · Shift+middle-drag to pan · wheel or Ctrl+middle-drag to zoom",
    summary:
      "Mouse (Pro/Engineer / Creo): middle-drag to orbit, Shift+middle-drag to pan, wheel or Ctrl+middle-drag to zoom. Touch: one finger orbits, two fingers pan and pinch to zoom, and a tap on a part of an assembly selects it.",
  },
};

function syncNavigationHints(style) {
  const copy = NAVIGATION_HINTS[style] || NAVIGATION_HINTS.cardis;
  if (sceneHintEl) sceneHintEl.textContent = copy.scene;
  if (keysMouseSummaryEl) keysMouseSummaryEl.textContent = copy.summary;
}

if (navStyleSelect) {
  navStyleSelect.value = navigationStyle;
  navStyleSelect.addEventListener("change", () => {
    navigationStyle = saveNavigationStyle(navStyleSelect.value);
    orbit.setNavigationStyle(navigationStyle);
    syncNavigationHints(navigationStyle);
    publishState();
  });
}
if (navigationStyle !== "cardis") {
  syncNavigationHints(navigationStyle);
}
function toggleKeys() {
  keysHelp.hidden = !keysHelp.hidden;
  keysBtn.setAttribute("aria-expanded", String(!keysHelp.hidden));
}
if (keysBtn && keysHelp) keysBtn.addEventListener("click", toggleKeys);
document.addEventListener("keydown", (ev) => {
  if (overlayController.isAnyDialogOpen()) return;
  if (ev.key === "Escape" && typeof reviewState !== "undefined" && reviewState.placingCallout) {
    setCalloutPlacementMode(false);
    ev.preventDefault();
    return;
  }
  if (ev.key === "Escape" && overlayController.isPopoverOpen()) return;
  if (ev.key === "Escape" && viewportContextMenu && viewportContextMenu.isOpen()) {
    viewportContextMenu.close({ restoreFocus: true });
    ev.preventDefault();
    return;
  }
  if (ev.key === "Escape" && measuring) {
    if (ev.defaultPrevented) return; // already handled on the canvas
    const pendingPick = pendingPicks.length > 0;
    if (pendingPick) {
      clearPendingPick();
      setMeasureStatus(measurePrompt(measureMode, 0), false);
    } else {
      setMeasuring(false);
      if (measureBtn && typeof measureBtn.focus === "function") measureBtn.focus();
    }
    ev.preventDefault();
    return;
  }
  const action = resolveShortcutAction(ev, shortcutMode, {
    canvas: els.canvas,
    stage: stageEl,
    activeElement: document.activeElement,
  });
  if (!action) return;
  const click = (id) => { const b = document.getElementById(id); if (b && !b.disabled && !b.hidden) b.click(); };
  switch (action) {
    case "fit": {
      fitToWindow({ forceFull: isFitAllShortcut(ev) });
      break;
    }
    case "view-iso": click("view-iso"); break;
    case "view-front": click("view-front"); break;
    case "view-back": click("view-back"); break;
    case "view-top": click("view-top"); break;
    case "view-bottom": click("view-bottom"); break;
    case "view-left": click("view-left"); break;
    case "view-right": click("view-right"); break;
    case "projection-toggle": click("projection-toggle"); break;
    case "orbit-mode-toggle": click("orbit-mode-toggle"); break;
    case "wire-toggle": click("wire-toggle"); break;
    case "xray-toggle": click("xray-toggle"); break;
    case "opacity-down": stepOpacity(-10); break;
    case "opacity-up": stepOpacity(10); break;
    case "edges-toggle": click("edges-toggle"); break;
    case "axes-toggle": click("axes-toggle"); break;
    case "grid-toggle": click("grid-toggle"); break;
    case "section-toggle": click("section-toggle"); break;
    case "measure-toggle": click("measure-toggle"); break;
    case "part-prev":
      if (!activePartBatch || activePartBatch.entries.length < 2) return;
      if (activePartBatch.index > 0) loadPartBatchEntry(activePartBatch.index - 1);
      break;
    case "part-next":
      if (!activePartBatch || activePartBatch.entries.length < 2) return;
      if (activePartBatch.index < activePartBatch.entries.length - 1) loadPartBatchEntry(activePartBatch.index + 1);
      break;
    case "saved-views-toggle": toggleSavedViewsPanel(); break;
    case "keys-help": if (keysHelp) toggleKeys(); break;
    default: return;
  }
  ev.preventDefault();
});
