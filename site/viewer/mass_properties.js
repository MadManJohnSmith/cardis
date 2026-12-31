/* Client-side mass properties math, unit conversion, material presets, and
   assembly mass rollup (Part mode + Assembly mode).

   Pure ES module with zero DOM or Three.js dependency so it runs identically
   in the browser and under Node unit tests (`node --test tests/*.mjs`).

   Anti-masking contract:
   - Never fabricate or display a numeric volume, centroid, or weight for
     open shells, non-manifold meshes, empty meshes, unresolved parts, or
     undecodable placements.
   - Surface area is always reported for decoded triangle meshes, even on
     open shells.
*/

export const MATERIAL_PRESETS = [
  { id: "aluminum-6061", label: "Aluminum 6061", densityGcm3: 2.70 },
  { id: "steel-304", label: "Steel 304", densityGcm3: 8.00 },
  { id: "titanium-ti6al4v", label: "Titanium Ti-6Al-4V", densityGcm3: 4.43 },
  { id: "abs", label: "ABS", densityGcm3: 1.04 },
  { id: "custom", label: "Custom", densityGcm3: null },
];

export const DEFAULT_MATERIAL_ID = "aluminum-6061";
export const DEFAULT_DENSITY_GCM3 = 2.70;
export const DEFAULT_UNIT = "mm";

export const UNIT_CONFIG = {
  mm: {
    id: "mm",
    label: "mm",
    areaLabel: "mm²",
    volumeLabel: "mm³",
    lengthFactor: 1.0,
    areaFactor: 1.0,
    volumeFactor: 1.0,
    lengthDecimals: 1,
    areaDecimals: 1,
    volumeDecimals: 1,
  },
  cm: {
    id: "cm",
    label: "cm",
    areaLabel: "cm²",
    volumeLabel: "cm³",
    lengthFactor: 0.1,
    areaFactor: 0.01,
    volumeFactor: 0.001,
    lengthDecimals: 2,
    areaDecimals: 2,
    volumeDecimals: 2,
  },
  in: {
    id: "in",
    label: "in",
    areaLabel: "in²",
    volumeLabel: "in³",
    lengthFactor: 1.0 / 25.4,
    areaFactor: 1.0 / (25.4 * 25.4),
    volumeFactor: 1.0 / (25.4 * 25.4 * 25.4),
    lengthDecimals: 2,
    areaDecimals: 2,
    volumeDecimals: 2,
  },
};

export function getUnitConfig(unit) {
  return UNIT_CONFIG[unit] || UNIT_CONFIG[DEFAULT_UNIT];
}

export function getMaterialPreset(id) {
  return MATERIAL_PRESETS.find((p) => p.id === id) || MATERIAL_PRESETS[0];
}

/**
 * Computes mass in grams from volume in mm³ and density in g/cm³.
 * Since 1 cm³ = 1,000 mm³, mass (g) = (volumeMm3 / 1000) * densityGcm3.
 * Returns null if volume or density is invalid/non-positive.
 *
 * @param {number|null|undefined} volumeMm3
 * @param {number|null|undefined} densityGcm3
 * @returns {number|null}
 */
export function computeMassGrams(volumeMm3, densityGcm3) {
  if (
    typeof volumeMm3 !== "number" ||
    !Number.isFinite(volumeMm3) ||
    volumeMm3 <= 0 ||
    typeof densityGcm3 !== "number" ||
    !Number.isFinite(densityGcm3) ||
    densityGcm3 <= 0
  ) {
    return null;
  }
  return (volumeMm3 / 1000.0) * densityGcm3;
}

function fmtNum(value, decimals) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  const normalized = Object.is(value, -0) || Math.abs(value) < 1e-12 ? 0 : value;
  return normalized.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

export function formatExtents(bbox, unit = DEFAULT_UNIT) {
  if (!bbox || !Array.isArray(bbox.min) || !Array.isArray(bbox.max)) return "—";
  const cfg = getUnitConfig(unit);
  const dx = Math.abs(Number(bbox.max[0]) - Number(bbox.min[0])) * cfg.lengthFactor;
  const dy = Math.abs(Number(bbox.max[1]) - Number(bbox.min[1])) * cfg.lengthFactor;
  const dz = Math.abs(Number(bbox.max[2]) - Number(bbox.min[2])) * cfg.lengthFactor;
  if (!Number.isFinite(dx) || !Number.isFinite(dy) || !Number.isFinite(dz)) return "—";
  return `${fmtNum(dx, cfg.lengthDecimals)} × ${fmtNum(dy, cfg.lengthDecimals)} × ${fmtNum(dz, cfg.lengthDecimals)} ${cfg.label}`;
}

export function formatArea(areaMm2, unit = DEFAULT_UNIT) {
  if (typeof areaMm2 !== "number" || !Number.isFinite(areaMm2)) return "—";
  const cfg = getUnitConfig(unit);
  return `${fmtNum(areaMm2 * cfg.areaFactor, cfg.areaDecimals)} ${cfg.areaLabel}`;
}

export function formatVolume(volumeMm3, unit = DEFAULT_UNIT) {
  if (typeof volumeMm3 !== "number" || !Number.isFinite(volumeMm3)) return "—";
  const cfg = getUnitConfig(unit);
  return `${fmtNum(volumeMm3 * cfg.volumeFactor, cfg.volumeDecimals)} ${cfg.volumeLabel}`;
}

export function formatPoint(pointMm, unit = DEFAULT_UNIT) {
  if (!Array.isArray(pointMm) || pointMm.length < 3) return "—";
  const cfg = getUnitConfig(unit);
  const x = Number(pointMm[0]) * cfg.lengthFactor;
  const y = Number(pointMm[1]) * cfg.lengthFactor;
  const z = Number(pointMm[2]) * cfg.lengthFactor;
  if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) return "—";
  return `(${fmtNum(x, cfg.lengthDecimals)}, ${fmtNum(y, cfg.lengthDecimals)}, ${fmtNum(z, cfg.lengthDecimals)}) ${cfg.label}`;
}

const GRAMS_PER_OUNCE = 28.349523125;
const GRAMS_PER_POUND = 453.59237;

export function formatMass(grams, unit = DEFAULT_UNIT) {
  if (typeof grams !== "number" || !Number.isFinite(grams) || grams < 0) return "—";
  if (unit === "in") {
    if (grams >= GRAMS_PER_POUND) {
      return `${fmtNum(grams / GRAMS_PER_POUND, 2)} lb`;
    }
    return `${fmtNum(grams / GRAMS_PER_OUNCE, 2)} oz`;
  }
  if (grams >= 1000.0) {
    return `${fmtNum(grams / 1000.0, 2)} kg`;
  }
  return `${fmtNum(grams, 1)} g`;
}

export function formatInvalidVolumeNotice(reason) {
  switch (reason) {
    case "open-shell":
      return "Open shell — volume, center of gravity, and mass are withheld because the mesh is not closed.";
    case "not-manifold":
      return "Non-manifold mesh — volume, center of gravity, and mass are withheld.";
    case "not-oriented":
      return "Inconsistent face winding — volume, center of gravity, and mass are withheld.";
    case "empty-mesh":
      return "Empty mesh — no solid volume or mass available.";
    case "zero-volume":
      return "Zero enclosed volume — center of gravity and mass are withheld.";
    case "ambiguous-shells":
      return "Ambiguous or overlapping shells — volume, center of gravity, and mass are withheld.";
    default:
      return "Not a closed solid — volume, center of gravity, and mass are withheld.";
  }
}

/**
 * Transforms a 3D point in CATIA space by a 7-tuple [tx, ty, tz, qw, qx, qy, qz]:
 *   p_world = R(q) * p_local + t
 * Matches `composeCatiaMatrix` in `site/viewer/assembly_scene.js`.
 *
 * @param {number[]} point - [x, y, z]
 * @param {number[]|null|undefined} transform - [tx, ty, tz, qw, qx, qy, qz]
 * @returns {number[]} [wx, wy, wz]
 */
export function transformPointByCatiaTuple(point, transform) {
  const px = Number(point[0]);
  const py = Number(point[1]);
  const pz = Number(point[2]);

  if (!Array.isArray(transform) || transform.length < 7) {
    return [px, py, pz];
  }

  const tx = Number(transform[0]);
  const ty = Number(transform[1]);
  const tz = Number(transform[2]);
  let qw = Number(transform[3]);
  let qx = Number(transform[4]);
  let qy = Number(transform[5]);
  let qz = Number(transform[6]);

  const lenSq = qw * qw + qx * qx + qy * qy + qz * qz;
  if (lenSq > 0) {
    const invLen = 1.0 / Math.sqrt(lenSq);
    qw *= invLen;
    qx *= invLen;
    qy *= invLen;
    qz *= invLen;
  } else {
    qw = 1.0;
    qx = 0.0;
    qy = 0.0;
    qz = 0.0;
  }

  // Standard quaternion vector rotation: v' = v + 2 * q_vec x (q_vec x v + qw * v)
  const ix = qw * px + qy * pz - qz * py;
  const iy = qw * py + qz * px - qx * pz;
  const iz = qw * pz + qx * py - qy * px;
  const iw = -qx * px - qy * py - qz * pz;

  const rx = ix * qw + iw * -qx + iy * -qz - iz * -qy;
  const ry = iy * qw + iw * -qy + iz * -qx - ix * -qz;
  const rz = iz * qw + iw * -qz + ix * -qy - iy * -qx;

  return [rx + tx, ry + ty, rz + tz];
}

/**
 * Builds a JSON-serializable snapshot of a part's mass properties in the
 * selected unit and material density for the "Copy JSON" action.
 */
export function buildMassPropertiesSnapshot({
  fileName = null,
  bbox = null,
  massProperties = null,
  unit = DEFAULT_UNIT,
  materialId = DEFAULT_MATERIAL_ID,
  densityGcm3 = DEFAULT_DENSITY_GCM3,
}) {
  const cfg = getUnitConfig(unit);
  const preset = getMaterialPreset(materialId);
  const mp = massProperties || null;
  const volumeValid = Boolean(mp && mp.volume_valid && typeof mp.volume === "number");
  const extents =
    bbox && Array.isArray(bbox.min) && Array.isArray(bbox.max)
      ? [
          Math.abs(bbox.max[0] - bbox.min[0]) * cfg.lengthFactor,
          Math.abs(bbox.max[1] - bbox.min[1]) * cfg.lengthFactor,
          Math.abs(bbox.max[2] - bbox.min[2]) * cfg.lengthFactor,
        ]
      : null;
  const massGrams = volumeValid ? computeMassGrams(mp.volume, densityGcm3) : null;

  return {
    file: fileName,
    unit: cfg.id,
    material: {
      preset: preset ? preset.id : "custom",
      label: preset ? preset.label : "Custom",
      density_g_cm3: Number.isFinite(densityGcm3) ? densityGcm3 : null,
    },
    extents,
    surface_area: mp && Number.isFinite(mp.surface_area) ? mp.surface_area * cfg.areaFactor : null,
    volume_valid: volumeValid,
    volume_invalid_reason: mp ? mp.volume_invalid_reason || null : "unavailable",
    volume: volumeValid ? mp.volume * cfg.volumeFactor : null,
    center_of_gravity:
      volumeValid && Array.isArray(mp.centroid)
        ? [
            mp.centroid[0] * cfg.lengthFactor,
            mp.centroid[1] * cfg.lengthFactor,
            mp.centroid[2] * cfg.lengthFactor,
          ]
        : null,
    mass_g: massGrams,
  };
}

/**
 * Aggregates surface area, volume, mass, and mass-weighted world-space
 * center of gravity across all placed and identity instances in an assembly.
 *
 * Strictly enforces anti-masking:
 * - Unresolved instances are excluded and counted in `excludedUnresolved`.
 * - Undecodable instances are excluded and counted in `excludedUndecodable`.
 * - Open-shell / non-manifold instances contribute to `totalSurfaceArea`
 *   (when decoded) but are excluded from volume/mass/CoG and counted in
 *   `excludedOpenShell`.
 *
 * @param {Array<Object>} instances - ProductInstanceRecord[]
 * @param {{ get: (pn: string) => any }|null} geometryPool
 * @param {number} [densityGcm3=DEFAULT_DENSITY_GCM3]
 */
export function computeAssemblyMassRollup(
  instances = [],
  geometryPool = null,
  densityGcm3 = DEFAULT_DENSITY_GCM3,
) {
  let totalSurfaceArea = 0.0;
  let totalVolume = 0.0;
  let weightedX = 0.0;
  let weightedY = 0.0;
  let weightedZ = 0.0;

  let includedSurfaceCount = 0;
  let includedSolidCount = 0;
  let excludedUnresolved = 0;
  let excludedUndecodable = 0;
  let excludedOpenShell = 0;
  let excludedUnavailable = 0;

  for (const inst of instances) {
    const status = String(inst?.placement_status || "placed").toLowerCase();
    if (status === "unresolved") {
      excludedUnresolved++;
      continue;
    }
    if (status === "undecodable") {
      excludedUndecodable++;
      continue;
    }

    const entry =
      geometryPool && typeof geometryPool.get === "function" && inst.part_number
        ? geometryPool.get(inst.part_number)
        : null;
    if (!entry) {
      excludedUnresolved++;
      continue;
    }

    const mp = entry.massProperties || entry.summary?.mass_properties || null;
    if (!mp) {
      excludedUnavailable++;
      continue;
    }

    if (typeof mp.surface_area === "number" && Number.isFinite(mp.surface_area)) {
      totalSurfaceArea += mp.surface_area;
      includedSurfaceCount++;
    }

    if (
      mp.volume_valid &&
      typeof mp.volume === "number" &&
      Number.isFinite(mp.volume) &&
      mp.volume > 0 &&
      Array.isArray(mp.centroid) &&
      mp.centroid.length >= 3
    ) {
      const transform =
        status === "identity"
          ? [0, 0, 0, 1, 0, 0, 0]
          : Array.isArray(inst.transform) && inst.transform.length >= 7
            ? inst.transform
            : [0, 0, 0, 1, 0, 0, 0];
      const worldCentroid = transformPointByCatiaTuple(mp.centroid, transform);
      totalVolume += mp.volume;
      weightedX += mp.volume * worldCentroid[0];
      weightedY += mp.volume * worldCentroid[1];
      weightedZ += mp.volume * worldCentroid[2];
      includedSolidCount++;
    } else {
      excludedOpenShell++;
    }
  }

  const worldCentroid =
    totalVolume > 0
      ? [weightedX / totalVolume, weightedY / totalVolume, weightedZ / totalVolume]
      : null;
  const totalMassGrams = includedSolidCount > 0 ? computeMassGrams(totalVolume, densityGcm3) : null;
  const excludedTotal =
    excludedUnresolved + excludedUndecodable + excludedOpenShell + excludedUnavailable;

  return {
    totalSurfaceArea: includedSurfaceCount > 0 ? totalSurfaceArea : null,
    totalVolume: includedSolidCount > 0 ? totalVolume : null,
    totalMassGrams,
    worldCentroid,
    includedSurfaceCount,
    includedSolidCount,
    excludedUnresolved,
    excludedUndecodable,
    excludedOpenShell,
    excludedUnavailable,
    excludedTotal,
    totalInstances: instances.length,
  };
}

/**
 * Builds a JSON-serializable snapshot of an assembly's mass rollup in the
 * selected unit and material density for the Assembly Mode "Copy JSON" action.
 */
export function buildAssemblyMassRollupSnapshot({
  productName = null,
  rollup = null,
  unit = DEFAULT_UNIT,
  materialId = DEFAULT_MATERIAL_ID,
  densityGcm3 = DEFAULT_DENSITY_GCM3,
}) {
  const cfg = getUnitConfig(unit);
  const preset = getMaterialPreset(materialId);
  const validDensity =
    typeof densityGcm3 === "number" && Number.isFinite(densityGcm3) && densityGcm3 > 0
      ? densityGcm3
      : null;
  const hasSolids = Boolean(rollup && rollup.includedSolidCount > 0 && typeof rollup.totalVolume === "number");
  const massGrams = hasSolids && validDensity !== null
    ? computeMassGrams(rollup.totalVolume, validDensity)
    : null;

  return {
    product: productName,
    unit: cfg.id,
    material: {
      preset: preset ? preset.id : "custom",
      label: preset ? preset.label : "Custom",
      density_g_cm3: validDensity,
    },
    surface_area:
      rollup && typeof rollup.totalSurfaceArea === "number" && Number.isFinite(rollup.totalSurfaceArea)
        ? rollup.totalSurfaceArea * cfg.areaFactor
        : null,
    total_volume: hasSolids ? rollup.totalVolume * cfg.volumeFactor : null,
    world_center_of_gravity:
      hasSolids && Array.isArray(rollup.worldCentroid)
        ? [
            rollup.worldCentroid[0] * cfg.lengthFactor,
            rollup.worldCentroid[1] * cfg.lengthFactor,
            rollup.worldCentroid[2] * cfg.lengthFactor,
          ]
        : null,
    mass_g: massGrams,
    mass_display: formatMass(massGrams, cfg.id),
    included_solid_count: rollup ? rollup.includedSolidCount : 0,
    included_surface_count: rollup ? rollup.includedSurfaceCount : 0,
    excluded: {
      unresolved: rollup ? rollup.excludedUnresolved : 0,
      undecodable: rollup ? rollup.excludedUndecodable : 0,
      open_shell: rollup ? rollup.excludedOpenShell : 0,
      unavailable: rollup ? rollup.excludedUnavailable : 0,
      total: rollup ? rollup.excludedTotal : 0,
    },
    total_instances: rollup ? rollup.totalInstances : 0,
  };
}
