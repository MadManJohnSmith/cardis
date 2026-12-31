/* Stencil-buffer solid section caps with procedural anti-aliased diagonal hatching.
   Pure ES module taking the Three.js namespace as a parameter so it can be unit-tested
   in Node.js without WebGL and used cleanly by viewer.js in both Part and Assembly modes. */

import {
  DEFAULT_CAP_COLOR,
  SECTION_AXES,
  buildClippingPlanes,
  normalizeCapColor,
} from "./section.js";

const CAP_VERTEX_SHADER = /* glsl */ `
#include <clipping_planes_pars_vertex>
varying vec3 vWorldPos;
void main() {
  vec4 worldPosition = modelMatrix * vec4(position, 1.0);
  vWorldPos = worldPosition.xyz;
  vec4 mvPosition = viewMatrix * worldPosition;
  gl_Position = projectionMatrix * mvPosition;
  #include <clipping_planes_vertex>
}
`;

const CAP_FRAGMENT_SHADER = /* glsl */ `
#include <clipping_planes_pars_fragment>
uniform vec3 uCapColor;
uniform float uHatchEnabled;
uniform float uBaseSpacing;
uniform int uAxisIndex;
varying vec3 vWorldPos;

float hatchBand(float coord, float spacing, float fw) {
  float safeSpacing = max(spacing, 1e-6);
  float phase = fract(coord / safeSpacing);
  float dist = min(phase, 1.0 - phase) * safeSpacing;
  float distPx = dist / max(fw, 1e-6);
  // Crisp ~1.35px anti-aliased drafting line
  return 1.0 - smoothstep(0.45, 1.25, distPx);
}

void main() {
  #include <clipping_planes_fragment>
  vec3 color = uCapColor;

  if (uHatchEnabled > 0.5) {
    // 45-degree diagonal world-space coordinate in the cut plane.
    // Alternate diagonal sign on Y so adjacent perpendicular caps distinguish cleanly.
    float coord;
    if (uAxisIndex == 0) {
      coord = vWorldPos.y + vWorldPos.z;
    } else if (uAxisIndex == 1) {
      coord = vWorldPos.x - vWorldPos.z;
    } else {
      coord = vWorldPos.x + vWorldPos.y;
    }

    float fw = fwidth(coord);
    // Keep apparent spacing around ~13 screen pixels via power-of-2 octave blending
    // so hatching stays legible at every zoom level without moire.
    float idealPeriod = max(fw * 13.0, 1e-6);
    float baseSpacing = max(uBaseSpacing, 1e-6);
    float lod = log2(max(idealPeriod / baseSpacing, 1e-4));
    float lod0 = floor(lod);
    float blend = fract(lod);

    float s0 = baseSpacing * exp2(lod0);
    float s1 = s0 * 2.0;
    float h0 = hatchBand(coord, s0, fw);
    float h1 = hatchBand(coord, s1, fw);
    float hatch = mix(h0, h1, smoothstep(0.25, 0.85, blend));

    // Automatic contrast against cap color so hatching reads clearly on light or dark themes.
    float luma = dot(uCapColor, vec3(0.299, 0.587, 0.114));
    vec3 lineColor = luma > 0.36
      ? mix(uCapColor, vec3(0.04, 0.05, 0.07), 0.65)
      : mix(uCapColor, vec3(0.96, 0.98, 1.0), 0.65);

    color = mix(uCapColor, lineColor, hatch);
  }

  gl_FragColor = vec4(color, 1.0);
  #include <colorspace_fragment>
}
`;

/**
 * Computes Euler rotation [rx, ry, rz] so a PlaneGeometry (default normal +Z)
 * faces outward from the kept half-space (opposite to the clipping plane's inward normal).
 */
export function capQuadRotation(axis, flipped) {
  if (axis === "x") {
    return [0, flipped ? -Math.PI / 2 : Math.PI / 2, 0];
  }
  if (axis === "y") {
    return [flipped ? Math.PI / 2 : -Math.PI / 2, 0, 0];
  }
  return [0, flipped ? Math.PI : 0, 0];
}

/**
 * Creates a reusable stencil-buffer solid cap & procedural hatching manager.
 *
 * - Shares source BufferGeometries by reference (zero geometry cloning).
 * - Never clones or mutates shared Part/Assembly materials.
 * - Uses per-axis stencil passes clipped solely by each axis's own plane,
 *   and clips each cap quad by all OTHER active section planes so multi-axis
 *   cuts meet cleanly at intersection lines with no floating cap remnants.
 * - Disposes all owned GPU geometries and materials cleanly via `dispose()`.
 */
export function createSectionCapManager(THREE) {
  const stencilScene = new THREE.Scene();
  stencilScene.name = "SectionStencilScene";
  const capScene = new THREE.Scene();
  capScene.name = "SectionCapScene";

  let initialized = false;
  let stencilBackMaterial = null;
  let stencilFrontMaterial = null;
  /** @type {Record<string, THREE.Mesh>} */
  let capMeshes = {};
  /** @type {THREE.Mesh[]} */
  const pooledStencilMeshes = [];

  function ensureInitialized() {
    if (initialized) return;

    stencilBackMaterial = new THREE.MeshBasicMaterial({
      colorWrite: false,
      depthWrite: false,
      depthTest: false,
      side: THREE.BackSide,
      stencilWrite: true,
      stencilFunc: THREE.AlwaysStencilFunc,
      stencilFail: THREE.IncrementWrapStencilOp,
      stencilZFail: THREE.IncrementWrapStencilOp,
      stencilZPass: THREE.IncrementWrapStencilOp,
    });

    stencilFrontMaterial = new THREE.MeshBasicMaterial({
      colorWrite: false,
      depthWrite: false,
      depthTest: false,
      side: THREE.FrontSide,
      stencilWrite: true,
      stencilFunc: THREE.AlwaysStencilFunc,
      stencilFail: THREE.DecrementWrapStencilOp,
      stencilZFail: THREE.DecrementWrapStencilOp,
      stencilZPass: THREE.DecrementWrapStencilOp,
    });

    capMeshes = {};
    SECTION_AXES.forEach((axis, idx) => {
      const geom = new THREE.PlaneGeometry(1, 1);
      const mat = new THREE.ShaderMaterial({
        vertexShader: CAP_VERTEX_SHADER,
        fragmentShader: CAP_FRAGMENT_SHADER,
        uniforms: {
          uCapColor: { value: new THREE.Color(DEFAULT_CAP_COLOR) },
          uHatchEnabled: { value: 0.0 },
          uBaseSpacing: { value: 1.0 },
          uAxisIndex: { value: idx },
        },
        clipping: true,
        side: THREE.FrontSide,
        depthTest: true,
        depthWrite: true,
        polygonOffset: true,
        polygonOffsetFactor: 1,
        polygonOffsetUnits: 1,
        stencilWrite: true,
        stencilRef: 0,
        stencilFunc: THREE.NotEqualStencilFunc,
        stencilFail: THREE.KeepStencilOp,
        stencilZFail: THREE.KeepStencilOp,
        stencilZPass: THREE.KeepStencilOp,
      });
      const mesh = new THREE.Mesh(geom, mat);
      mesh.name = `section-cap-${axis}`;
      mesh.frustumCulled = false;
      mesh.visible = false;
      capScene.add(mesh);
      capMeshes[axis] = mesh;
    });

    initialized = true;
  }

  /**
   * Collects visible solid meshes from the active scene roots into pooled stencil wrappers.
   * Returns the number of synced solid meshes.
   */
  function syncFromSources(roots, skipMaterials = null) {
    let count = 0;
    const visit = (obj) => {
      if (!obj || !obj.visible) return;
      if (obj.isMesh && obj.geometry) {
        if (!skipMaterials || !skipMaterials.has(obj.material)) {
          let proxy = pooledStencilMeshes[count];
          if (!proxy) {
            proxy = new THREE.Mesh(obj.geometry, stencilBackMaterial);
            proxy.matrixAutoUpdate = false;
            proxy.frustumCulled = false;
            stencilScene.add(proxy);
            pooledStencilMeshes.push(proxy);
          } else {
            proxy.geometry = obj.geometry;
          }
          proxy.matrix.copy(obj.matrixWorld);
          proxy.matrixWorld.copy(obj.matrixWorld);
          proxy.visible = true;
          count += 1;
        }
      }
      if (obj.children && obj.children.length > 0) {
        for (let i = 0; i < obj.children.length; i += 1) {
          visit(obj.children[i]);
        }
      }
    };
    if (Array.isArray(roots)) {
      for (const root of roots) visit(root);
    }
    for (let i = count; i < pooledStencilMeshes.length; i += 1) {
      pooledStencilMeshes[i].visible = false;
      pooledStencilMeshes[i].geometry = null;
    }
    return count;
  }

  /**
   * Updates cap quad transforms and shader uniforms for the active section state and fit bounds.
   */
  function updateCaps(sectionState, fit, descriptors) {
    const r = Math.max(fit && fit.radius ? fit.radius : 0, 1e-6);
    const size = r * 2.5;
    const cx = fit && fit.center ? fit.center.x || 0 : 0;
    const cy = fit && fit.center ? fit.center.y || 0 : 0;
    const cz = fit && fit.center ? fit.center.z || 0 : 0;
    const capHex = normalizeCapColor(sectionState.capColor, DEFAULT_CAP_COLOR);
    const hatchVal = sectionState.showHatching ? 1.0 : 0.0;
    const baseSpacing = Math.max(r * 0.05, 1e-4);

    for (const axis of SECTION_AXES) {
      const mesh = capMeshes[axis];
      if (!mesh) continue;
      mesh.visible = false;
    }

    for (const desc of descriptors) {
      const mesh = capMeshes[desc.axis];
      if (!mesh) continue;
      mesh.position.set(cx, cy, cz);
      mesh.position[desc.axis] = desc.offset;
      const [rx, ry, rz] = capQuadRotation(desc.axis, desc.flipped);
      mesh.rotation.set(rx, ry, rz);
      mesh.scale.set(size, size, 1);
      mesh.updateMatrixWorld(true);

      const u = mesh.material.uniforms;
      u.uCapColor.value.set(capHex);
      u.uHatchEnabled.value = hatchVal;
      u.uBaseSpacing.value = baseSpacing;
    }
  }

  /**
   * Renders solid stencil caps for all active section axes.
   */
  function render(renderer, camera, sectionState, fit, roots, skipMaterials = null) {
    if (!sectionState || !sectionState.open || !sectionState.showCaps) return false;
    const descriptors = buildClippingPlanes(sectionState, fit);
    if (descriptors.length === 0) return false;

    ensureInitialized();
    const meshCount = syncFromSources(roots, skipMaterials);
    if (meshCount === 0) return false;

    const planeEntries = descriptors.map((d) => ({
      axis: d.axis,
      plane: new THREE.Plane(
        new THREE.Vector3(d.normal[0], d.normal[1], d.normal[2]),
        d.constant,
      ),
    }));

    updateCaps(sectionState, fit, descriptors);

    const savedClipping = renderer.clippingPlanes;
    const savedAutoClear = renderer.autoClear;
    renderer.autoClear = false;

    try {
      for (let i = 0; i < planeEntries.length; i += 1) {
        const entry = planeEntries[i];
        const otherPlanes = [];
        for (let j = 0; j < planeEntries.length; j += 1) {
          if (j !== i) otherPlanes.push(planeEntries[j].plane);
        }

        // 1. Clear stencil buffer for this axis pass.
        renderer.clearStencil();

        // 2. Render backfaces (+1) and frontfaces (-1) clipped ONLY by this axis's plane.
        renderer.clippingPlanes = [entry.plane];
        stencilScene.overrideMaterial = stencilBackMaterial;
        renderer.render(stencilScene, camera);
        stencilScene.overrideMaterial = stencilFrontMaterial;
        renderer.render(stencilScene, camera);
        stencilScene.overrideMaterial = null;

        // 3. Render this axis's cap quad where stencil != 0, clipped by all OTHER active planes.
        for (const axis of SECTION_AXES) {
          if (capMeshes[axis]) capMeshes[axis].visible = axis === entry.axis;
        }
        renderer.clippingPlanes = otherPlanes;
        renderer.render(capScene, camera);
      }
    } finally {
      stencilScene.overrideMaterial = null;
      for (const axis of SECTION_AXES) {
        if (capMeshes[axis]) capMeshes[axis].visible = false;
      }
      renderer.clippingPlanes = savedClipping;
      renderer.autoClear = savedAutoClear;
    }

    return true;
  }

  /**
   * Disposes all stencil materials, cap geometries, and cap materials cleanly.
   * Never disposes source scene geometries.
   */
  function dispose() {
    for (const proxy of pooledStencilMeshes) {
      proxy.geometry = null;
      proxy.material = null;
      stencilScene.remove(proxy);
    }
    pooledStencilMeshes.length = 0;

    if (stencilBackMaterial) {
      stencilBackMaterial.dispose();
      stencilBackMaterial = null;
    }
    if (stencilFrontMaterial) {
      stencilFrontMaterial.dispose();
      stencilFrontMaterial = null;
    }

    for (const axis of Object.keys(capMeshes)) {
      const mesh = capMeshes[axis];
      if (!mesh) continue;
      capScene.remove(mesh);
      if (mesh.geometry) mesh.geometry.dispose();
      if (mesh.material) mesh.material.dispose();
    }
    capMeshes = {};
    initialized = false;
  }

  return {
    render,
    dispose,
    get isInitialized() {
      return initialized;
    },
    getCapMeshes() {
      return { ...capMeshes };
    },
    getPooledStencilCount() {
      return pooledStencilMeshes.length;
    },
  };
}
