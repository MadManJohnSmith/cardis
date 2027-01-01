/* Procedural PMREM studio IBL environments and 256x256 MatCap texture
   generators for the CARDIS 3D viewer. Uses only vendored Three.js APIs
   from three.module.min.js with zero external image assets or network calls. */

import * as THREE from "./three.module.min.js";

export const MATCAP_SIZE = 256;

const VALID_ENV_PRESETS = new Set(["off", "studio", "softbox", "outdoor"]);
const VALID_MATCAP_PRESETS = new Set(["none", "clay", "chrome", "zebra"]);

function clamp01(v) {
  return v < 0 ? 0 : v > 1 ? 1 : v;
}

function smoothstep(edge0, edge1, x) {
  const t = clamp01((x - edge0) / (edge1 - edge0));
  return t * t * (3 - 2 * t);
}

function mix(a, b, t) {
  return a + (b - a) * t;
}

function linearToSrgbByte(v) {
  const c = clamp01(v);
  const s = c <= 0.0031308 ? c * 12.92 : 1.055 * Math.pow(c, 1 / 2.4) - 0.055;
  return Math.round(clamp01(s) * 255);
}

function addEmissivePanel(scene, colorHex, intensity, width, height, position, lookAtTarget) {
  const color = new THREE.Color(colorHex).multiplyScalar(intensity);
  const mat = new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide });
  const geom = new THREE.PlaneGeometry(width, height);
  const mesh = new THREE.Mesh(geom, mat);
  mesh.position.set(position[0], position[1], position[2]);
  if (lookAtTarget) {
    mesh.lookAt(lookAtTarget[0], lookAtTarget[1], lookAtTarget[2]);
  }
  scene.add(mesh);
  return mesh;
}

function createGradientDome(topHex, horizonHex, bottomHex, sunDir = null) {
  const geom = new THREE.SphereGeometry(24, 32, 20);
  const pos = geom.getAttribute("position");
  const colors = new Float32Array(pos.count * 3);
  const top = new THREE.Color(topHex);
  const horizon = new THREE.Color(horizonHex);
  const bottom = new THREE.Color(bottomHex);
  const sunColor = new THREE.Color(0xfff6e5).multiplyScalar(4.2);
  const tmp = new THREE.Color();
  const dir = new THREE.Vector3();

  for (let i = 0; i < pos.count; i++) {
    dir.set(pos.getX(i), pos.getY(i), pos.getZ(i)).normalize();
    const y = dir.y;
    if (y >= 0) {
      const t = Math.pow(clamp01(y), 0.65);
      tmp.copy(horizon).lerp(top, t);
    } else {
      const t = Math.pow(clamp01(-y), 0.55);
      tmp.copy(horizon).lerp(bottom, t);
    }
    if (sunDir) {
      const sunDot = dir.dot(sunDir);
      if (sunDot > 0.94) {
        const halo = smoothstep(0.94, 0.992, sunDot);
        tmp.lerp(sunColor, halo);
      }
    }
    colors[i * 3] = tmp.r;
    colors[i * 3 + 1] = tmp.g;
    colors[i * 3 + 2] = tmp.b;
  }

  geom.setAttribute("color", new THREE.BufferAttribute(colors, 3));
  const mat = new THREE.MeshBasicMaterial({
    vertexColors: true,
    side: THREE.BackSide,
  });
  return new THREE.Mesh(geom, mat);
}

/**
 * Builds a temporary Three.js Scene representing the requested procedural
 * environment preset for baking with THREE.PMREMGenerator.fromScene().
 *
 * @param {"off"|"studio"|"softbox"|"outdoor"} preset
 * @returns {THREE.Scene|null}
 */
export function buildEnvironmentScene(preset) {
  if (preset === "off" || !VALID_ENV_PRESETS.has(preset)) {
    return null;
  }

  const envScene = new THREE.Scene();

  if (preset === "studio") {
    envScene.background = new THREE.Color(0x14171c);
    // Dark studio enclosure for high-contrast metallic specular breaks
    const roomGeom = new THREE.BoxGeometry(28, 22, 28);
    const roomMat = new THREE.MeshBasicMaterial({
      color: 0x1a1e26,
      side: THREE.BackSide,
    });
    envScene.add(new THREE.Mesh(roomGeom, roomMat));

    // Overhead key softbox
    addEmissivePanel(envScene, 0xffffff, 3.8, 12, 8, [0, 10.5, 2], [0, 0, 0]);
    // Warm right fill card
    addEmissivePanel(envScene, 0xffe8d2, 2.5, 9, 10, [11.5, 3.5, 5], [0, 0, 0]);
    // Cool left rim strip
    addEmissivePanel(envScene, 0xc7e0ff, 2.8, 6, 12, [-11.5, 4.5, -3], [0, 0, 0]);
    // Crisp rear-top kicker for edge separation on fillets
    addEmissivePanel(envScene, 0xeef5ff, 3.2, 10, 3.5, [0, 7.5, -11], [0, 0, 0]);
    // Subtle neutral floor bounce card
    addEmissivePanel(envScene, 0x3b4250, 0.9, 18, 18, [0, -10.5, 0], [0, 0, 0]);
    return envScene;
  }

  if (preset === "softbox") {
    envScene.background = new THREE.Color(0xd8dde6);
    // High-key wrap-around photographic light tent
    const tent = createGradientDome(0xf8f9fb, 0xdce2ec, 0x7c8492);
    envScene.add(tent);

    // Broad diffused overhead dome strip
    addEmissivePanel(envScene, 0xffffff, 2.4, 18, 14, [0, 11, 0], [0, 0, 0]);
    // Wide wrap-around side diffusers
    addEmissivePanel(envScene, 0xfaf7f2, 1.9, 16, 10, [12, 2, 2], [0, 0, 0]);
    addEmissivePanel(envScene, 0xf2f7ff, 1.9, 16, 10, [-12, 2, -2], [0, 0, 0]);
    // Subtle dark horizon rib for readable curvature contrast
    addEmissivePanel(envScene, 0x383e48, 0.45, 22, 2.2, [0, -1.5, 13], [0, 0, 0]);
    return envScene;
  }

  // "outdoor": sky-to-ground gradient dome + bright sun highlight
  envScene.background = new THREE.Color(0x9ec4e8);
  const sunDir = new THREE.Vector3(0.55, 0.62, 0.56).normalize();
  const skyDome = createGradientDome(0x3a78c2, 0xe8eff7, 0x4b473f, sunDir);
  envScene.add(skyDome);
  // Secondary sky fill bounce
  addEmissivePanel(envScene, 0xdbeeff, 1.6, 14, 8, [-10, 8, -6], [0, 0, 0]);
  return envScene;
}

function disposeSceneResources(envScene) {
  if (!envScene) return;
  envScene.traverse((child) => {
    if (child.geometry && typeof child.geometry.dispose === "function") {
      child.geometry.dispose();
    }
    if (child.material) {
      const mats = Array.isArray(child.material) ? child.material : [child.material];
      for (const m of mats) {
        if (m && typeof m.dispose === "function") m.dispose();
      }
    }
  });
}

/**
 * Fills an RGBA Uint8ClampedArray (width * height * 4) with a procedural
 * spherical MatCap shading image for the given preset.
 * Pure math — runs identically in browsers and Node unit tests.
 *
 * @param {"clay"|"chrome"|"zebra"} preset
 * @param {number} size
 * @param {Uint8ClampedArray} data
 */
export function fillMatcapPixels(preset, size, data) {
  const half = size * 0.5;
  // Normalized light directions for clay & chrome
  const keyLen = Math.hypot(-0.38, 0.62, 0.69);
  const kx = -0.38 / keyLen;
  const ky = 0.62 / keyLen;
  const kz = 0.69 / keyLen;

  const fillLen = Math.hypot(0.65, 0.18, 0.74);
  const fx = 0.65 / fillLen;
  const fy = 0.18 / fillLen;
  const fz = 0.74 / fillLen;

  for (let py = 0; py < size; py++) {
    // Three.js MatCap UV: v=1 is top (+Y), canvas row 0 is top
    const ny = 1 - ((py + 0.5) / half);
    for (let px = 0; px < size; px++) {
      const nx = (px + 0.5) / half - 1;
      const r2 = nx * nx + ny * ny;

      // Clamp normals outside the unit disk to the rim so bilinear filtering
      // near silhouette edges never samples black background pixels.
      let sx = nx;
      let sy = ny;
      let sz = 0;
      if (r2 >= 1) {
        const inv = 1 / Math.sqrt(r2);
        sx = nx * inv;
        sy = ny * inv;
        sz = 0;
      } else {
        sz = Math.sqrt(1 - r2);
      }

      let r = 0.5;
      let g = 0.5;
      let b = 0.5;

      if (preset === "clay") {
        // Warm neutral sculptural stoneware clay
        const nDotKey = Math.max(0, sx * kx + sy * ky + sz * kz);
        const nDotFill = Math.max(0, sx * fx + sy * fy + sz * fz);
        const hemi = 0.5 + 0.5 * sy;
        const rim = Math.pow(1 - clamp01(sz), 2.4);

        const diffuse = 0.16 + 0.68 * Math.pow(nDotKey, 0.92) + 0.22 * nDotFill + 0.1 * hemi;
        // Subtle soft ceramic sheen
        const hx = kx;
        const hy = ky;
        const hz = kz + 1;
        const hLen = Math.hypot(hx, hy, hz);
        const spec = Math.pow(Math.max(0, (sx * hx + sy * hy + sz * hz) / hLen), 24) * 0.14;

        // Warm clay base tint (#d8cfc3)
        r = diffuse * 0.85 + spec * 0.95 + rim * 0.08;
        g = diffuse * 0.77 + spec * 0.9 + rim * 0.075;
        b = diffuse * 0.7 + spec * 0.84 + rim * 0.07;
      } else if (preset === "chrome") {
        // Reflection vector R = 2*(N·V)*N - V with V = (0, 0, 1)
        const rx = 2 * sz * sx;
        const ry = 2 * sz * sy;
        const rz = 2 * sz * sz - 1;

        // Studio horizon reflection band: sky -> crisp dark horizon -> ground bounce
        const horizonBand = Math.exp(-Math.pow((ry + 0.06) * 5.2, 2));
        let skyR, skyG, skyB;
        if (ry >= 0) {
          const t = Math.pow(clamp01(ry), 0.55);
          skyR = mix(0.88, 0.22, t);
          skyG = mix(0.91, 0.28, t);
          skyB = mix(0.96, 0.38, t);
        } else {
          const t = Math.pow(clamp01(-ry), 0.5);
          skyR = mix(0.12, 0.32, t);
          skyG = mix(0.14, 0.34, t);
          skyB = mix(0.18, 0.38, t);
        }

        // Dark studio horizon cut
        const cut = 1 - 0.78 * horizonBand;
        r = skyR * cut;
        g = skyG * cut;
        b = skyB * cut;

        // Crisp overhead studio softbox window reflection
        const boxX = smoothstep(0.68, 0.42, Math.abs(rx - 0.12));
        const boxY = smoothstep(0.28, 0.46, ry) * smoothstep(0.88, 0.72, ry);
        const softbox = boxX * boxY;
        r = mix(r, 1.0, softbox * 0.92);
        g = mix(g, 1.0, softbox * 0.93);
        b = mix(b, 1.0, softbox * 0.96);

        // Secondary rim light strip on left
        const rimStrip =
          smoothstep(-0.35, -0.58, rx) *
          smoothstep(-0.92, -0.75, rx) *
          smoothstep(-0.3, 0.15, ry) *
          smoothstep(0.75, 0.45, ry);
        r = mix(r, 0.88, rimStrip * 0.75);
        g = mix(g, 0.93, rimStrip * 0.75);
        b = mix(b, 1.0, rimStrip * 0.82);

        // Tight specular hotspot
        const specDot = Math.max(0, rx * kx + ry * ky + rz * kz);
        const hot = Math.pow(specDot, 42) * 0.95;
        r += hot;
        g += hot;
        b += hot;

        // Fresnel metallic edge lift
        const fresnel = Math.pow(1 - clamp01(sz), 3.0) * 0.22;
        r += fresnel * 0.85;
        g += fresnel * 0.92;
        b += fresnel;
      } else if (preset === "zebra") {
        // High-contrast CAD curvature-continuity zebra reflection stripes
        const ry = 2 * sz * sy;
        const rx = 2 * sz * sx;
        // Slight diagonal tilt (12 deg) makes horizontal & vertical fillets equally readable
        const coord = ry * 0.978 + rx * 0.208;
        const freq = 9.0;
        const wave = Math.sin(coord * Math.PI * freq);
        // Antialiased crisp step between dark charcoal (#15181d) and bright white (#f5f7fa)
        const stripe = smoothstep(-0.14, 0.14, wave);
        // Subtle grazing-angle shading so silhouette depth remains legible
        const depthShade = 0.86 + 0.14 * sz;
        r = mix(0.025, 0.93, stripe) * depthShade;
        g = mix(0.028, 0.95, stripe) * depthShade;
        b = mix(0.036, 0.98, stripe) * depthShade;
      }

      const idx = (py * size + px) * 4;
      data[idx] = linearToSrgbByte(r);
      data[idx + 1] = linearToSrgbByte(g);
      data[idx + 2] = linearToSrgbByte(b);
      data[idx + 3] = 255;
    }
  }
}

/**
 * Generates a 256x256 procedural MatCap texture on an offscreen canvas
 * (or DataTexture fallback in non-DOM environments).
 *
 * @param {"none"|"clay"|"chrome"|"zebra"} preset
 * @param {number} [size=MATCAP_SIZE]
 * @returns {THREE.Texture|null}
 */
export function createMatcapTexture(preset, size = MATCAP_SIZE) {
  if (!preset || preset === "none" || !VALID_MATCAP_PRESETS.has(preset)) {
    return null;
  }

  const dim = Math.max(16, Math.round(Number(size) || MATCAP_SIZE));

  if (typeof document !== "undefined" && typeof document.createElement === "function") {
    const canvas = document.createElement("canvas");
    canvas.width = dim;
    canvas.height = dim;
    const ctx = canvas.getContext && canvas.getContext("2d");
    if (ctx && typeof ctx.createImageData === "function") {
      const imgData = ctx.createImageData(dim, dim);
      fillMatcapPixels(preset, dim, imgData.data);
      ctx.putImageData(imgData, 0, 0);
      const tex = new THREE.CanvasTexture(canvas);
      tex.colorSpace = THREE.SRGBColorSpace;
      tex.needsUpdate = true;
      return tex;
    }
  }

  // Headless Node fallback using DataTexture
  const raw = new Uint8ClampedArray(dim * dim * 4);
  fillMatcapPixels(preset, dim, raw);
  const tex = new THREE.DataTexture(new Uint8Array(raw.buffer), dim, dim);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.flipY = true;
  tex.needsUpdate = true;
  return tex;
}

/**
 * Manages procedural PMREM environment targets and MatCap textures for a
 * WebGLRenderer + Scene pair, disposing prior GPU resources on mode switch
 * and regenerating cleanly after webglcontextrestored.
 *
 * @param {THREE.WebGLRenderer|null} renderer
 */
export function createShadingEnvironmentManager(renderer) {
  let pmremGenerator = null;
  let envRenderTarget = null;
  let currentEnvPreset = "off";
  let currentMatcapPreset = "none";
  let currentMatcapTexture = null;

  function disposePmrem() {
    if (envRenderTarget) {
      envRenderTarget.dispose();
      envRenderTarget = null;
    }
    if (pmremGenerator) {
      pmremGenerator.dispose();
      pmremGenerator = null;
    }
  }

  function disposeMatcap() {
    if (currentMatcapTexture) {
      currentMatcapTexture.dispose();
      currentMatcapTexture = null;
    }
  }

  function ensurePmremGenerator() {
    if (
      !renderer ||
      typeof THREE.PMREMGenerator !== "function" ||
      typeof renderer.compile !== "function" ||
      typeof renderer.getRenderTarget !== "function" ||
      typeof renderer.setRenderTarget !== "function"
    ) {
      return null;
    }
    if (!pmremGenerator) {
      try {
        pmremGenerator = new THREE.PMREMGenerator(renderer);
        if (typeof pmremGenerator.compileEquirectangularShader === "function") {
          pmremGenerator.compileEquirectangularShader();
        }
      } catch {
        pmremGenerator = null;
        return null;
      }
    }
    return pmremGenerator;
  }

  /**
   * Builds (or clears) the PMREM environment texture for `preset` and applies
   * `scene.environment` + renderer tone mapping.
   *
   * @param {"off"|"studio"|"softbox"|"outdoor"} preset
   * @param {THREE.Scene} scene
   * @param {{ force?: boolean }} [options]
   * @returns {THREE.Texture|null}
   */
  function applyEnvironment(preset, scene, options = {}) {
    const nextPreset = VALID_ENV_PRESETS.has(preset) ? preset : "off";
    const force = !!(options && options.force);

    if (!force && nextPreset === currentEnvPreset && (nextPreset === "off" || envRenderTarget)) {
      if (scene) {
        scene.environment = envRenderTarget ? envRenderTarget.texture : null;
      }
      if (renderer) {
        renderer.toneMapping =
          nextPreset !== "off" ? THREE.ACESFilmicToneMapping : THREE.NoToneMapping;
        renderer.toneMappingExposure = 1.0;
      }
      return envRenderTarget ? envRenderTarget.texture : null;
    }

    if (envRenderTarget) {
      envRenderTarget.dispose();
      envRenderTarget = null;
    }
    currentEnvPreset = nextPreset;

    if (nextPreset === "off") {
      if (scene) scene.environment = null;
      if (renderer) {
        renderer.toneMapping = THREE.NoToneMapping;
        renderer.toneMappingExposure = 1.0;
      }
      return null;
    }

    const gen = ensurePmremGenerator();
    const envScene = buildEnvironmentScene(nextPreset);
    if (gen && envScene) {
      try {
        envRenderTarget = gen.fromScene(envScene, 0.04);
      } finally {
        disposeSceneResources(envScene);
      }
    } else if (envScene) {
      disposeSceneResources(envScene);
    }

    const envTex = envRenderTarget ? envRenderTarget.texture : null;
    if (scene) {
      scene.environment = envTex;
    }
    if (renderer) {
      renderer.toneMapping = envTex ? THREE.ACESFilmicToneMapping : THREE.NoToneMapping;
      renderer.toneMappingExposure = 1.0;
    }
    return envTex;
  }

  /**
   * Generates (or clears) the active 256x256 MatCap texture, disposing any
   * previous MatCap texture first.
   *
   * @param {"none"|"clay"|"chrome"|"zebra"} preset
   * @param {{ force?: boolean }} [options]
   * @returns {THREE.Texture|null}
   */
  function getMatcapTexture(preset, options = {}) {
    const nextPreset = VALID_MATCAP_PRESETS.has(preset) ? preset : "none";
    const force = !!(options && options.force);

    if (!force && nextPreset === currentMatcapPreset) {
      return currentMatcapTexture;
    }

    disposeMatcap();
    currentMatcapPreset = nextPreset;
    if (nextPreset === "none") {
      return null;
    }
    currentMatcapTexture = createMatcapTexture(nextPreset, MATCAP_SIZE);
    return currentMatcapTexture;
  }

  /**
   * Disposes GPU targets and regenerates the active environment + MatCap
   * textures cleanly (e.g. after webglcontextrestored).
   *
   * @param {THREE.Scene} scene
   * @returns {{ environment: THREE.Texture|null, matcap: THREE.Texture|null }}
   */
  function regenerate(scene) {
    const savedEnv = currentEnvPreset;
    const savedMatcap = currentMatcapPreset;
    disposePmrem();
    disposeMatcap();
    const environment = applyEnvironment(savedEnv, scene, { force: true });
    const matcap = getMatcapTexture(savedMatcap, { force: true });
    return { environment, matcap };
  }

  function dispose(scene = null) {
    disposePmrem();
    disposeMatcap();
    currentEnvPreset = "off";
    currentMatcapPreset = "none";
    if (scene) scene.environment = null;
  }

  return {
    applyEnvironment,
    getMatcapTexture,
    regenerate,
    dispose,
    get envPreset() {
      return currentEnvPreset;
    },
    get matcapPreset() {
      return currentMatcapPreset;
    },
    get environmentTexture() {
      return envRenderTarget ? envRenderTarget.texture : null;
    },
    get matcapTexture() {
      return currentMatcapTexture;
    },
  };
}
