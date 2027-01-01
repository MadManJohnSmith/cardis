/* Interactive Assembly UI & Classification Tree Engine (Phase 6, Ticket P3-V5)
   Design Authority: docs/specs/phase6-assembly-viewer-spec.md §4.1, §4.3, §6, §7, §8
   Prior Art: site/viewer/catalog.js, site/viewer/ingest.js, site/viewer/assembly_scene.js

   Implements:
   1. The 4 Canonical Classification Badges (§4.1, §3.2, §6.2):
      - Placed (Green #22c55e / var(--color-success))
      - Identity (Cyan/Blue #06b6d4 / var(--color-info))
      - Unresolved Part (Amber/Yellow #f59e0b / var(--color-warning)) - MUST BE VISIBLE (never omitted)
      - Undecodable Placement (Red/Rose #ef4444 / var(--color-danger)) - ANTI-MASKING (never origin identity)
   2. Hierarchical Instance Tree View with root product row and instance list:
      - Visibility toggle button (eye icon) calling scene.setInstanceVisibility(id, bool)
      - Camera focus/isolate button (crosshair icon) calling scene.isolateInstance(id)
      - Instance Name (instance_name) and Part Number (part_number)
      - Status Badge with explanatory tooltip
   3. Instance Inspector Panel:
      - Instance Name & Part Number
      - Pairing Rule used (triple, desc_block, bare_pair)
      - Classification State & details
      - Coordinate Transform Table: Translation [X, Y, Z] in mm, Quaternion [Qw, Qx, Qy, Qz] (w-first)
   4. Toolbar Controls:
      - Exploded View slider (lambda in [0.0, 3.0], default 0.0) with real-time value display
      - Summary bar: total count, placed count, identity count, unresolved count, undecodable count
      - Assembly switcher for multi-product ingestion disambiguation (§4.3)
   5. Pure ES module style with zero external dependencies.

   Compatible with browser DOM and headless environments.
*/

import { escapeHtml } from "./html_escape.js";

// --- 1. Classification Status & Pairing Constants (Spec §3.2) -----------------

import { computeEulerDegrees } from "./assembly_scene.js";
import { t } from "./i18n_helper.js";
import {
  DEFAULT_DENSITY_GCM3,
  DEFAULT_MATERIAL_ID,
  DEFAULT_UNIT,
  MATERIAL_PRESETS,
  computeAssemblyMassRollup,
  computeMassGrams,
  formatArea,
  formatExtents,
  formatInvalidVolumeNotice,
  formatMass,
  formatPoint,
  formatVolume,
  getMaterialPreset,
  getUnitConfig,
  transformPointByCatiaTuple,
} from "./mass_properties.js";

export const STATUS_PLACED = "placed";
export const STATUS_IDENTITY = "identity";
export const STATUS_UNRESOLVED = "unresolved";
export const STATUS_UNDECODABLE = "undecodable";

export const PAIRING_RULE_TRIPLE = "triple";
export const PAIRING_RULE_DESC_BLOCK = "desc_block";
export const PAIRING_RULE_BARE_PAIR = "bare_pair";

/**
 * Metadata configuration for the 4 canonical classification badges.
 */
export const BADGE_CONFIG = {
  [STATUS_PLACED]: {
    label: "Placed",
    badgeClass: "badge-placed",
    pillClass: "pill good",
    colorHex: "#22c55e",
    cssVar: "var(--color-success)",
    tooltip: "Placed at its 3D position in the assembly",
  },
  [STATUS_IDENTITY]: {
    label: "At origin",
    badgeClass: "badge-identity",
    pillClass: "pill neutral",
    colorHex: "#06b6d4",
    cssVar: "var(--color-info)",
    tooltip: "Placed at the assembly origin (0, 0, 0)",
  },
  [STATUS_UNRESOLVED]: {
    label: "Missing part",
    badgeClass: "badge-unresolved",
    pillClass: "pill warn",
    colorHex: "#f59e0b",
    cssVar: "var(--color-warning)",
    tooltip: "Part file not found — listed in the tree but not shown in 3D",
  },
  [STATUS_UNDECODABLE]: {
    label: "Placement unavailable",
    badgeClass: "badge-undecodable",
    pillClass: "pill bad",
    colorHex: "#ef4444",
    cssVar: "var(--color-danger)",
    tooltip: "Position could not be read — hidden instead of placed at the origin",
  },
};

export const DEFAULT_FLAT_PREVIEW_NOTE =
  "Repeated CATProduct occurrences and placement transforms are not reconstructed in this preview.";

/**
 * Returns true when an assembly document represents a flat world-space mesh preview
 * rather than a decoded CATProduct placement hierarchy.
 *
 * @param {Object|null|undefined} doc
 * @returns {boolean}
 */
export function isFlatPreviewDocument(doc) {
  if (!doc || typeof doc !== "object") return false;
  return (
    doc.flat_preview === true ||
    doc.is_flat_preview === true ||
    doc.schema === "catpart-viewer-flat-assembly-v1" ||
    doc.coordinate_frame === "mesh-assembly-world" ||
    doc.kind === "s42-hosted-mesh-preview"
  );
}

/**
 * Normalizes a flat assembly manifest (e.g. assets/s42/assembly.json) into a document
 * shape consumed by AssemblyUI.setAssembly without implying certified CATProduct
 * placement transforms.
 *
 * @param {Object|null|undefined} manifest
 * @returns {Object|null}
 */
export function normalizeFlatAssemblyDocument(manifest) {
  if (!manifest || !Array.isArray(manifest.instances)) return null;
  const title =
    (typeof manifest.title === "string" && manifest.title.trim()) ||
    (typeof manifest.product_name === "string" && manifest.product_name.trim()) ||
    (typeof manifest.source_product === "string" && manifest.source_product.trim()) ||
    "Flat assembly preview";
  const previewNote =
    typeof manifest.preview_note === "string" && manifest.preview_note.trim()
      ? manifest.preview_note.trim()
      : DEFAULT_FLAT_PREVIEW_NOTE;

  return {
    product_name: title,
    title,
    schema: manifest.schema || "catpart-viewer-flat-assembly-v1",
    coordinate_frame: manifest.coordinate_frame || "mesh-assembly-world",
    source_product: manifest.source_product || null,
    preview_note: previewNote,
    flat_preview: true,
    instances: manifest.instances.map((inst) => ({
      instance_name: String(inst.instance_name),
      part_number: String(inst.part_number || inst.instance_name),
      placement_status: inst.placement_status || STATUS_IDENTITY,
      transform: Array.isArray(inst.transform) ? [...inst.transform] : null,
      vertex_count: Number.isFinite(inst.vertex_count) ? inst.vertex_count : null,
      triangle_count: Number.isFinite(inst.triangle_count) ? inst.triangle_count : null,
      flat_preview: true,
      preview_note: previewNote,
    })),
  };
}

// --- 2. SVG Icon Templates ---------------------------------------------------

export const SVG_ICONS = {
  eyeOpen:
    '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>',
  eyeClosed:
    '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>',
  crosshair:
    '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="22" y1="12" x2="18" y2="12"/><line x1="6" y1="12" x2="2" y2="12"/><line x1="12" y1="6" x2="12" y2="2"/><line x1="12" y1="22" x2="12" y2="18"/></svg>',
  assembly:
    '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/></svg>',
  part:
    '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/></svg>',
  download:
    '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>',
};

// --- 3. Formatting & HTML Helpers --------------------------------------------

export { escapeHtml };

/**
 * Formats a floating-point coordinate value with fixed precision.
 *
 * @param {number} val
 * @param {number} [precision=4]
 * @returns {string}
 */
export function formatCoordinate(val, precision = 4) {
  if (typeof val !== "number" || Number.isNaN(val)) return "0.0000";
  if (!Number.isFinite(val)) return String(val);
  const clean = Math.abs(val) < 1e-12 ? 0.0 : val;
  return clean.toFixed(precision);
}

/**
 * Escapes a single field according to RFC 4180 CSV rules. Text that a
 * spreadsheet would read as a formula gets a leading apostrophe; numbers,
 * including negative coordinates, are left as they are.
 *
 * @param {any} value
 * @returns {string}
 */
export function escapeCsvField(value) {
  if (value === null || value === undefined) return "";
  let str = String(value);
  if (/^[=+\-@\t\r]/.test(str) && !/^-?\d+(\.\d+)?$/.test(str)) {
    str = `'${str}`;
  }
  if (/[",\r\n]/.test(str)) {
    return `"${str.replaceAll('"', '""')}"`;
  }
  return str;
}

/**
 * Extracts validated translation coordinates [tx, ty, tz] for BOM export while
 * strictly enforcing the anti-masking invariant:
 * - undecodable placements NEVER emit origin zeros (returns null)
 * - unresolved placements without a finite decoded transform emit null (never fabricated zeros)
 * - identity placements emit canonical [0, 0, 0]
 * - placed instances emit their finite decoded [tx, ty, tz]
 *
 * @param {Object} record
 * @returns {number[]|null}
 */
function extractBomTranslation(record) {
  const status = normalizeStatus(record.placement_status);
  if (status === STATUS_UNDECODABLE) {
    return null;
  }
  if (status === STATUS_IDENTITY) {
    return [0, 0, 0];
  }
  const t = record.transform;
  if (Array.isArray(t) && t.length >= 3) {
    const tx = Number(t[0]);
    const ty = Number(t[1]);
    const tz = Number(t[2]);
    if (Number.isFinite(tx) && Number.isFinite(ty) && Number.isFinite(tz)) {
      return [
        Math.abs(tx) < 1e-12 ? 0 : tx,
        Math.abs(ty) < 1e-12 ? 0 : ty,
        Math.abs(tz) < 1e-12 ? 0 : tz,
      ];
    }
  }
  return null;
}

/**
 * Normalizes near-zero floating-point values (including -0) to canonical 0.
 *
 * @param {number} val
 * @returns {number}
 */
function cleanZero(val) {
  return Math.abs(val) < 1e-12 ? 0 : val;
}

/**
 * Extracts cached geometric and mass properties for a single BOM instance row
 * from a GeometryPool entry while strictly enforcing the anti-masking contract:
 * - unresolved and undecodable instances ALWAYS emit null for every metric
 * - open-shell / non-manifold instances emit extents and surface area when
 *   available, withhold volume, world CoG, and mass as null, and record
 *   volume_invalid_reason
 *
 * @param {Object} rec
 * @param {string} status
 * @param {{ get: (pn: string) => any }|null} geometryPool
 * @param {Object} unitCfg
 * @param {number} densityGcm3
 * @returns {Object}
 */
function extractBomGeometryAndMass(rec, status, geometryPool, unitCfg, densityGcm3) {
  const empty = {
    bbox_extents: null,
    surface_area: null,
    volume_valid: null,
    volume_invalid_reason: null,
    volume: null,
    world_center_of_gravity: null,
    mass_g: null,
  };

  if (status !== STATUS_PLACED && status !== STATUS_IDENTITY) {
    return empty;
  }

  const pn = String(rec.part_number || "");
  const poolEntry =
    pn && geometryPool && typeof geometryPool.get === "function"
      ? geometryPool.get(pn)
      : null;
  if (!poolEntry) {
    return empty;
  }

  const instSummary = poolEntry.summary || null;
  const instMassProps =
    poolEntry.massProperties ||
    (instSummary && instSummary.mass_properties) ||
    null;
  const instMetrics = poolEntry.metrics || null;
  const instBbox =
    poolEntry.boundingBox ||
    (instSummary && instSummary.bounding_box) ||
    (instMetrics && instMetrics.boundingBox) ||
    null;

  let bboxExtents = null;
  if (
    instBbox &&
    Array.isArray(instBbox.min) &&
    Array.isArray(instBbox.max) &&
    instBbox.min.length >= 3 &&
    instBbox.max.length >= 3
  ) {
    const dx = Math.abs(Number(instBbox.max[0]) - Number(instBbox.min[0])) * unitCfg.lengthFactor;
    const dy = Math.abs(Number(instBbox.max[1]) - Number(instBbox.min[1])) * unitCfg.lengthFactor;
    const dz = Math.abs(Number(instBbox.max[2]) - Number(instBbox.min[2])) * unitCfg.lengthFactor;
    if (Number.isFinite(dx) && Number.isFinite(dy) && Number.isFinite(dz)) {
      bboxExtents = [cleanZero(dx), cleanZero(dy), cleanZero(dz)];
    }
  } else if (
    instMetrics &&
    Array.isArray(instMetrics.dimensions) &&
    instMetrics.dimensions.length >= 3 &&
    (instMetrics.triangleCount === undefined || instMetrics.triangleCount > 0)
  ) {
    const dx = Math.abs(Number(instMetrics.dimensions[0])) * unitCfg.lengthFactor;
    const dy = Math.abs(Number(instMetrics.dimensions[1])) * unitCfg.lengthFactor;
    const dz = Math.abs(Number(instMetrics.dimensions[2])) * unitCfg.lengthFactor;
    if (Number.isFinite(dx) && Number.isFinite(dy) && Number.isFinite(dz)) {
      bboxExtents = [cleanZero(dx), cleanZero(dy), cleanZero(dz)];
    }
  }

  let surfaceAreaMm2 = null;
  if (instMassProps && typeof instMassProps.surface_area === "number" && Number.isFinite(instMassProps.surface_area)) {
    surfaceAreaMm2 = instMassProps.surface_area;
  } else if (
    instMetrics &&
    typeof instMetrics.surfaceArea === "number" &&
    Number.isFinite(instMetrics.surfaceArea) &&
    (instMetrics.triangleCount === undefined || instMetrics.triangleCount > 0)
  ) {
    surfaceAreaMm2 = instMetrics.surfaceArea;
  }
  const surfaceArea =
    surfaceAreaMm2 !== null ? cleanZero(surfaceAreaMm2 * unitCfg.areaFactor) : null;

  let volumeValid = null;
  let volumeInvalidReason = null;
  let volume = null;
  let worldCenterOfGravity = null;
  let massG = null;

  if (instMassProps) {
    const hasValidVolume = Boolean(
      instMassProps.volume_valid &&
        typeof instMassProps.volume === "number" &&
        Number.isFinite(instMassProps.volume) &&
        instMassProps.volume > 0,
    );
    if (hasValidVolume) {
      volumeValid = true;
      volumeInvalidReason = null;
      volume = cleanZero(instMassProps.volume * unitCfg.volumeFactor);
      const rawMass = computeMassGrams(instMassProps.volume, densityGcm3);
      massG = rawMass !== null ? cleanZero(rawMass) : null;
      if (Array.isArray(instMassProps.centroid) && instMassProps.centroid.length >= 3) {
        const resolvedTransform =
          status === STATUS_IDENTITY
            ? [0, 0, 0, 1, 0, 0, 0]
            : Array.isArray(rec.transform) && rec.transform.length >= 7
              ? rec.transform
              : [0, 0, 0, 1, 0, 0, 0];
        const worldMm = transformPointByCatiaTuple(instMassProps.centroid, resolvedTransform);
        if (
          Number.isFinite(worldMm[0]) &&
          Number.isFinite(worldMm[1]) &&
          Number.isFinite(worldMm[2])
        ) {
          worldCenterOfGravity = [
            cleanZero(worldMm[0] * unitCfg.lengthFactor),
            cleanZero(worldMm[1] * unitCfg.lengthFactor),
            cleanZero(worldMm[2] * unitCfg.lengthFactor),
          ];
        }
      }
    } else {
      volumeValid = false;
      volumeInvalidReason = instMassProps.volume_invalid_reason
        ? String(instMassProps.volume_invalid_reason)
        : instMassProps.volume === 0
          ? "zero-volume"
          : "invalid";
    }
  } else if (instMetrics) {
    if (
      instMetrics.closureStatus === "closed-manifold" &&
      typeof instMetrics.volume === "number" &&
      Number.isFinite(instMetrics.volume) &&
      instMetrics.volume > 0
    ) {
      volumeValid = true;
      volumeInvalidReason = null;
      volume = cleanZero(instMetrics.volume * unitCfg.volumeFactor);
      const rawMass = computeMassGrams(instMetrics.volume, densityGcm3);
      massG = rawMass !== null ? cleanZero(rawMass) : null;
    } else if (instMetrics.closureStatus || instMetrics.volumeUnavailableReason) {
      volumeValid = false;
      volumeInvalidReason =
        instMetrics.closureStatus && instMetrics.closureStatus !== "closed-manifold"
          ? String(instMetrics.closureStatus)
          : instMetrics.volumeUnavailableReason
            ? String(instMetrics.volumeUnavailableReason)
            : "invalid";
    }
  }

  return {
    bbox_extents: bboxExtents,
    surface_area: surfaceArea,
    volume_valid: volumeValid,
    volume_invalid_reason: volumeInvalidReason,
    volume,
    world_center_of_gravity: worldCenterOfGravity,
    mass_g: massG,
  };
}

/**
 * Builds a structured Bill of Materials (BOM) object from an instance map,
 * optional ProductStructureDocument metadata, and optional mass/geometry context.
 *
 * @param {Map<string, Object>|Object[]} instanceSource
 * @param {Object|null} [currentDocument=null]
 * @param {Object} [options={}]
 * @param {{ get: (pn: string) => any }|null} [options.geometryPool=null]
 * @param {string} [options.unit=DEFAULT_UNIT]
 * @param {string} [options.materialId=DEFAULT_MATERIAL_ID]
 * @param {number} [options.densityGcm3]
 * @param {boolean} [options.flatPreview]
 * @returns {Object}
 */
export function buildBomData(instanceSource, currentDocument = null, options = {}) {
  const opts = options || {};
  const records = instanceSource instanceof Map
    ? Array.from(instanceSource.values())
    : Array.isArray(instanceSource)
    ? instanceSource
    : [];

  const geometryPool = opts.geometryPool || null;
  const unitCfg = getUnitConfig(opts.unit || DEFAULT_UNIT);
  const materialId = opts.materialId || DEFAULT_MATERIAL_ID;
  const preset = getMaterialPreset(materialId);
  const densityGcm3 =
    typeof opts.densityGcm3 === "number" && Number.isFinite(opts.densityGcm3)
      ? opts.densityGcm3
      : preset && typeof preset.densityGcm3 === "number" && Number.isFinite(preset.densityGcm3)
        ? preset.densityGcm3
        : DEFAULT_DENSITY_GCM3;
  const isFlatPreview =
    opts.flatPreview !== undefined
      ? Boolean(opts.flatPreview)
      : Boolean(currentDocument && currentDocument.flat_preview);

  const partCounts = Object.create(null);
  const counts = {
    total: records.length,
    placed: 0,
    identity: 0,
    unresolved: 0,
    undecodable: 0,
  };

  for (const rec of records) {
    const pn = String(rec.part_number || "");
    partCounts[pn] = (partCounts[pn] || 0) + 1;
    const status = normalizeStatus(rec.placement_status);
    if (status === STATUS_PLACED) counts.placed++;
    else if (status === STATUS_IDENTITY) counts.identity++;
    else if (status === STATUS_UNRESOLVED) counts.unresolved++;
    else if (status === STATUS_UNDECODABLE) counts.undecodable++;
  }

  const instances = records.map((rec) => {
    const pn = String(rec.part_number || "");
    const status = normalizeStatus(rec.placement_status);
    const translation = extractBomTranslation(rec);
    const geomMass = extractBomGeometryAndMass(rec, status, geometryPool, unitCfg, densityGcm3);
    return {
      instance_name: String(rec.instance_name || ""),
      part_number: pn,
      quantity: partCounts[pn] || 1,
      placement_status: status,
      pairing_rule: rec.pairing_rule ? String(rec.pairing_rule) : "",
      translation_mm: translation,
      tx_mm: translation ? translation[0] : null,
      ty_mm: translation ? translation[1] : null,
      tz_mm: translation ? translation[2] : null,
      ...geomMass,
    };
  });

  const cleanPartCounts = {};
  for (const key of Object.keys(partCounts)) {
    cleanPartCounts[key] = partCounts[key];
  }

  let rollup = null;
  if (!isFlatPreview) {
    const rawRollup = computeAssemblyMassRollup(records, geometryPool, densityGcm3);
    rollup = {
      total_surface_area:
        rawRollup.totalSurfaceArea !== null
          ? cleanZero(rawRollup.totalSurfaceArea * unitCfg.areaFactor)
          : null,
      total_volume:
        rawRollup.totalVolume !== null
          ? cleanZero(rawRollup.totalVolume * unitCfg.volumeFactor)
          : null,
      total_mass_g:
        rawRollup.totalMassGrams !== null ? cleanZero(rawRollup.totalMassGrams) : null,
      world_center_of_gravity: Array.isArray(rawRollup.worldCentroid)
        ? [
            cleanZero(rawRollup.worldCentroid[0] * unitCfg.lengthFactor),
            cleanZero(rawRollup.worldCentroid[1] * unitCfg.lengthFactor),
            cleanZero(rawRollup.worldCentroid[2] * unitCfg.lengthFactor),
          ]
        : null,
      included_surface_count: rawRollup.includedSurfaceCount,
      included_solid_count: rawRollup.includedSolidCount,
      excluded_unresolved: rawRollup.excludedUnresolved,
      excluded_undecodable: rawRollup.excludedUndecodable,
      excluded_open_shell: rawRollup.excludedOpenShell,
      excluded_unavailable: rawRollup.excludedUnavailable,
      excluded_total: rawRollup.excludedTotal,
      total_instances: rawRollup.totalInstances,
    };
  }

  return {
    schema: "cardis-bom-v1",
    exported_at: new Date().toISOString(),
    assembly: {
      product_name: (currentDocument && currentDocument.product_name) || "Assembly Root",
      detected_version: (currentDocument && currentDocument.detected_version) || null,
      total_instances: counts.total,
      counts,
    },
    mass_properties: {
      unit: unitCfg.id,
      material: {
        preset: preset ? preset.id : "custom",
        label: preset ? preset.label : "Custom",
        density_g_cm3: Number.isFinite(densityGcm3) ? densityGcm3 : null,
      },
      rollup,
    },
    part_counts: cleanPartCounts,
    instances,
  };
}

/**
 * Serializes the assembly BOM to an RFC 4180 compliant CSV string.
 * Undecodable placements (and unresolved placements without finite transforms)
 * emit empty coordinate, geometry, and mass fields rather than fabricated zeros.
 *
 * @param {Map<string, Object>|Object[]} instanceSource
 * @param {Object|null} [currentDocument=null]
 * @param {Object} [options={}]
 * @returns {string}
 */
export function serializeBomCsv(instanceSource, currentDocument = null, options = {}) {
  const bom = buildBomData(instanceSource, currentDocument, options);
  const unit = bom.mass_properties.unit;
  const headers = [
    "instance_name",
    "part_number",
    "quantity",
    "placement_status",
    "pairing_rule",
    "tx_mm",
    "ty_mm",
    "tz_mm",
    `bbox_dx_${unit}`,
    `bbox_dy_${unit}`,
    `bbox_dz_${unit}`,
    `surface_area_${unit}2`,
    `volume_${unit}3`,
    `cog_x_${unit}`,
    `cog_y_${unit}`,
    `cog_z_${unit}`,
    "mass_g",
    "volume_status",
  ];
  const lines = [headers.join(",")];

  for (const row of bom.instances) {
    const tx = row.tx_mm !== null ? formatCoordinate(row.tx_mm) : "";
    const ty = row.ty_mm !== null ? formatCoordinate(row.ty_mm) : "";
    const tz = row.tz_mm !== null ? formatCoordinate(row.tz_mm) : "";
    const dx = row.bbox_extents ? formatCoordinate(row.bbox_extents[0]) : "";
    const dy = row.bbox_extents ? formatCoordinate(row.bbox_extents[1]) : "";
    const dz = row.bbox_extents ? formatCoordinate(row.bbox_extents[2]) : "";
    const area = row.surface_area !== null ? formatCoordinate(row.surface_area) : "";
    const vol = row.volume !== null ? formatCoordinate(row.volume) : "";
    const cogX = row.world_center_of_gravity ? formatCoordinate(row.world_center_of_gravity[0]) : "";
    const cogY = row.world_center_of_gravity ? formatCoordinate(row.world_center_of_gravity[1]) : "";
    const cogZ = row.world_center_of_gravity ? formatCoordinate(row.world_center_of_gravity[2]) : "";
    const mass = row.mass_g !== null ? formatCoordinate(row.mass_g) : "";
    const volumeStatus =
      row.volume_valid === true
        ? "valid"
        : row.volume_valid === false
          ? row.volume_invalid_reason || "invalid"
          : "";
    lines.push(
      [
        escapeCsvField(row.instance_name),
        escapeCsvField(row.part_number),
        escapeCsvField(row.quantity),
        escapeCsvField(row.placement_status),
        escapeCsvField(row.pairing_rule),
        escapeCsvField(tx),
        escapeCsvField(ty),
        escapeCsvField(tz),
        escapeCsvField(dx),
        escapeCsvField(dy),
        escapeCsvField(dz),
        escapeCsvField(area),
        escapeCsvField(vol),
        escapeCsvField(cogX),
        escapeCsvField(cogY),
        escapeCsvField(cogZ),
        escapeCsvField(mass),
        escapeCsvField(volumeStatus),
      ].join(",")
    );
  }

  return lines.join("\r\n") + "\r\n";
}

/**
 * Serializes the assembly BOM to a formatted JSON string containing assembly
 * metadata, mass properties rollup, part counts, and instance rows.
 *
 * @param {Map<string, Object>|Object[]} instanceSource
 * @param {Object|null} [currentDocument=null]
 * @param {Object} [options={}]
 * @returns {string}
 */
export function serializeBomJson(instanceSource, currentDocument = null, options = {}) {
  const bom = buildBomData(instanceSource, currentDocument, options);
  return JSON.stringify(bom, null, 2) + "\n";
}

/**
 * Sanitizes a product name into a safe BOM download filename stem.
 *
 * @param {string|null|undefined} productName
 * @returns {string}
 */
function bomFilenameBase(productName) {
  const raw = String(productName || "assembly").trim();
  const stripped = raw.replace(/\.(catproduct|catpart|zip)$/i, "");
  const clean = stripped.replace(/[^a-zA-Z0-9._-]+/g, "_").replace(/^_+|_+$/g, "");
  return clean || "assembly";
}

/**
 * Normalizes status string to canonical lower-case form.
 *
 * @param {string} status
 * @returns {string}
 */
export function normalizeStatus(status) {
  if (!status) return STATUS_PLACED;
  const s = String(status).trim().toLowerCase();
  if (s.includes("unresolved") || s.includes("missing")) return STATUS_UNRESOLVED;
  if (s.includes("undecodable") || s.includes("unavailable")) return STATUS_UNDECODABLE;
  if (s.includes("identity") || s.includes("origin")) return STATUS_IDENTITY;
  if (s.includes("placed")) return STATUS_PLACED;
  return s;
}

/**
 * Returns true when every instance in a non-empty list shares origin identity placement
 * (making radial explode offsets produce no separation).
 *
 * @param {Object[]} instances
 * @returns {boolean}
 */
export function allInstancesShareOriginIdentity(instances) {
  if (!Array.isArray(instances) || instances.length === 0) return false;
  return instances.every((inst) => {
    if (!inst) return false;
    if (normalizeStatus(inst.placement_status) !== STATUS_IDENTITY) return false;
    const t = inst.transform;
    if (Array.isArray(t) && t.length >= 3) {
      return Math.abs(Number(t[0]) || 0) < 1e-9 &&
        Math.abs(Number(t[1]) || 0) < 1e-9 &&
        Math.abs(Number(t[2]) || 0) < 1e-9;
    }
    return true;
  });
}

/**
 * Returns the DOM element ID for the shared accessible status description node.
 *
 * @param {string} status
 * @returns {string}
 */
export function getStatusDescriptionId(status) {
  return `assembly-status-desc-${normalizeStatus(status)}`;
}

function resolveFallbackVolumeReason(metrics) {
  if (!metrics) return null;
  if (metrics.closureStatus === "open-shell") return "open-shell";
  if (metrics.closureStatus === "non-manifold") return "not-manifold";
  return null;
}

function resolveFallbackBbox(metrics) {
  if (!metrics) return null;
  if (metrics.boundingBox && Array.isArray(metrics.boundingBox.min) && Array.isArray(metrics.boundingBox.max)) {
    return metrics.boundingBox;
  }
  if (Array.isArray(metrics.dimensions) && metrics.dimensions.length >= 3) {
    return { min: [0, 0, 0], max: metrics.dimensions };
  }
  return null;
}

/**
 * Resolves the target Document instance from an explicit argument or global `document`.
 *
 * @param {any} [doc=null]
 * @returns {any}
 */
function resolveDocument(doc) {
  const d = doc || (typeof document !== "undefined" ? document : null);
  if (!d) {
    throw new Error("A Document instance is required when global document is unavailable.");
  }
  return d;
}

// --- 5. DOM Element Factory Functions ----------------------------------------

/**
 * Creates a DOM element for a canonical classification badge.
 *
 * @param {string} status
 * @param {Object} [options={}]
 * @param {any} [doc=null]
 * @returns {any}
 */
export function createBadgeElement(status, options = {}, doc = null) {
  const d = resolveDocument(doc);
  const norm = normalizeStatus(status);
  const cfg = BADGE_CONFIG[norm] || BADGE_CONFIG[STATUS_PLACED];
  const tooltip = options.customTooltip || cfg.tooltip;

  const span = d.createElement("span");
  span.className = `status-badge ${cfg.badgeClass} ${cfg.pillClass}${options.extraClass ? ` ${options.extraClass}` : ""}`;
  span.title = tooltip;
  span.setAttribute("data-status", norm);
  span.setAttribute("aria-describedby", options.describedBy || getStatusDescriptionId(norm));
  if (options.includeDescription) {
    const labelSpan = d.createElement("span");
    labelSpan.className = "badge-label";
    labelSpan.textContent = cfg.label;
    span.appendChild(labelSpan);

    const sepSpan = d.createElement("span");
    sepSpan.className = "sr-only";
    sepSpan.textContent = ": ";
    span.appendChild(sepSpan);

    const descSpan = d.createElement("span");
    descSpan.className = "badge-desc sr-only";
    descSpan.textContent = tooltip;
    span.appendChild(descSpan);
  } else {
    span.textContent = cfg.label;
  }
  return span;
}

/**
 * Creates shared visually hidden status description nodes referenced by aria-describedby.
 *
 * @param {any} [doc=null]
 * @returns {any}
 */
export function createStatusDescriptionsElement(doc = null) {
  const d = resolveDocument(doc);
  const container = d.createElement("div");
  container.className = "assembly-status-descriptions sr-only";

  for (const status of [STATUS_PLACED, STATUS_IDENTITY, STATUS_UNRESOLVED, STATUS_UNDECODABLE]) {
    const cfg = BADGE_CONFIG[status];
    const span = d.createElement("span");
    span.id = getStatusDescriptionId(status);
    span.setAttribute("data-status", status);
    span.textContent = cfg.tooltip;
    container.appendChild(span);
  }

  return container;
}

/**
 * Creates an expandable status legend for keyboard and touch users.
 *
 * @param {any} [doc=null]
 * @returns {any}
 */
export function createStatusLegendElement(doc = null) {
  const d = resolveDocument(doc);
  const details = d.createElement("details");
  details.className = "status-legend";

  const summary = d.createElement("summary");
  summary.textContent = "Status legend";
  details.appendChild(summary);

  const dl = d.createElement("dl");
  dl.className = "status-legend-list";

  for (const status of [STATUS_PLACED, STATUS_IDENTITY, STATUS_UNRESOLVED, STATUS_UNDECODABLE]) {
    const cfg = BADGE_CONFIG[status];
    const item = d.createElement("div");
    item.className = "status-legend-item";

    const dt = d.createElement("dt");
    const badge = d.createElement("span");
    badge.className = `status-badge ${cfg.badgeClass} ${cfg.pillClass}`;
    badge.setAttribute("data-status", status);
    badge.textContent = cfg.label;
    dt.appendChild(badge);
    item.appendChild(dt);

    const dd = d.createElement("dd");
    dd.textContent = cfg.tooltip;
    item.appendChild(dd);

    dl.appendChild(item);
  }

  details.appendChild(dl);
  return details;
}

/**
 * Creates the Root Product Row DOM element.
 *
 * @param {Object} rootInfo
 * @param {Object} [counts={}]
 * @param {any} [doc=null]
 * @returns {any}
 */
export function createRootRowElement(rootInfo = {}, counts = {}, doc = null, options = {}) {
  const d = resolveDocument(doc);
  const name = rootInfo.name || "Assembly Root";
  const ver = rootInfo.detectedVersion ? ` (${rootInfo.detectedVersion})` : "";
  const total = Number(counts.total || 0);
  const placed = Number(counts.placed || 0);
  const identity = Number(counts.identity || 0);
  const unresolved = Number(counts.unresolved || 0);
  const undecodable = Number(counts.undecodable || 0);

  const container = d.createElement("div");
  container.className = "tree-root-container";

  const rootRow = d.createElement("div");
  rootRow.className = "tree-root-row";
  rootRow.setAttribute("data-root-name", name);

  const info = d.createElement("div");
  info.className = "root-info";

  const title = d.createElement("div");
  title.className = "root-title";

  const iconSpan = d.createElement("span");
  iconSpan.className = "root-icon";
  iconSpan.innerHTML = SVG_ICONS.assembly;
  title.appendChild(iconSpan);

  const nameEl = d.createElement("strong");
  nameEl.className = "root-name";
  nameEl.textContent = name;
  title.appendChild(nameEl);

  if (ver) {
    const verEl = d.createElement("span");
    verEl.className = "root-ver dim";
    verEl.textContent = ver;
    title.appendChild(verEl);
  }
  info.appendChild(title);

  const countsEl = d.createElement("div");
  countsEl.className = "root-counts dim";

  if (rootInfo.flatPreview || counts.flatPreview || options.flatPreview) {
    const summarySpan = d.createElement("span");
    summarySpan.textContent = `${total} part${total === 1 ? "" : "s"} · Flat mesh preview`;
    countsEl.appendChild(summarySpan);
  } else {
    const totalSpan = d.createElement("span");
    totalSpan.textContent = `${total} instance${total === 1 ? "" : "s"} `;
    countsEl.appendChild(totalSpan);

    const breakdownSpan = d.createElement("span");
    breakdownSpan.className = "count-breakdown";
    breakdownSpan.textContent = `(${placed} placed, ${identity} identity, ${unresolved} unresolved, ${undecodable} undecodable)`;
    countsEl.appendChild(breakdownSpan);
  }

  info.appendChild(countsEl);
  rootRow.appendChild(info);
  container.appendChild(rootRow);

  return container;
}

/** Statuses with no spatial placement: never shown in the 3D view. */
function isNotSpatial(status) {
  return status === STATUS_UNRESOLVED || status === STATUS_UNDECODABLE;
}

/**
 * Creates an individual tree node list item DOM element.
 *
 * @param {Object} instance - ProductInstanceRecord
 * @param {Object} [options={}]
 * @param {any} [doc=null]
 * @returns {any}
 */
function _createTreeNodeParts(instance, options = {}, doc = null) {
  const d = resolveDocument(doc);
  const name = String(instance.instance_name);
  const pn = String(instance.part_number || "");
  const normStatus = normalizeStatus(instance.placement_status);
  const isUnresolved = normStatus === STATUS_UNRESOLVED;
  const isHidden = isNotSpatial(normStatus);
  const isVisible = options.visible !== false && !isHidden;
  const hiddenTitle = isUnresolved ? "Part missing from catalog" : "Part could not be decoded";
  const isIsolated = !!options.isolated;
  const isSelected = !!options.selected;

  const node = d.createElement("div");
  node.className = `tree-node status-${normStatus}${isSelected ? " selected" : ""}`;
  node.setAttribute("data-instance-id", name);
  node.setAttribute("data-part-number", pn);
  node.setAttribute("data-status", normStatus);
  node.setAttribute("role", "row");
  node.setAttribute("aria-selected", isSelected ? "true" : "false");

  const row = d.createElement("div");
  row.className = "node-row";
  row.setAttribute("role", "presentation");

  // Visibility button cell (both SVG states rendered once; CSS switches via .is-hidden / :disabled)
  const visCell = d.createElement("span");
  visCell.className = "node-cell node-cell-vis";
  visCell.setAttribute("role", "gridcell");

  const visBtn = d.createElement("button");
  visBtn.type = "button";
  visBtn.className = `inst-vis-toggle icon-btn${!isVisible && !isHidden ? " is-hidden" : ""}`;
  visBtn.setAttribute("data-instance-id", name);
  visBtn.setAttribute("aria-label", `Toggle visibility for ${name}`);
  visBtn.setAttribute("aria-pressed", String(isVisible));
  visBtn.setAttribute("tabindex", "-1");
  if (isHidden) {
    visBtn.disabled = true;
    visBtn.title = hiddenTitle;
  } else {
    visBtn.title = isVisible ? "Hide instance" : "Show instance";
  }
  visBtn.innerHTML =
    `<span class="icon-eye-open" aria-hidden="true">${SVG_ICONS.eyeOpen}</span>` +
    `<span class="icon-eye-closed" aria-hidden="true">${SVG_ICONS.eyeClosed}</span>`;
  visCell.appendChild(visBtn);
  row.appendChild(visCell);

  // Isolate button cell
  const isoCell = d.createElement("span");
  isoCell.className = "node-cell node-cell-iso";
  isoCell.setAttribute("role", "gridcell");

  const isoBtn = d.createElement("button");
  isoBtn.type = "button";
  isoBtn.className = `inst-isolate-btn icon-btn${isIsolated ? " is-isolated" : ""}`;
  isoBtn.setAttribute("data-instance-id", name);
  isoBtn.setAttribute("aria-label", `Isolate ${name}`);
  isoBtn.setAttribute("aria-pressed", String(isIsolated));
  isoBtn.setAttribute("tabindex", "-1");
  if (isHidden) {
    isoBtn.disabled = true;
    isoBtn.title = hiddenTitle;
  } else {
    isoBtn.title = isIsolated ? "Restore all instances" : "Isolate instance";
  }
  isoBtn.innerHTML = SVG_ICONS.crosshair;
  isoCell.appendChild(isoBtn);
  row.appendChild(isoCell);

  // Select button cell
  const selCell = d.createElement("span");
  selCell.className = "node-cell node-cell-select";
  selCell.setAttribute("role", "gridcell");

  const selBtn = d.createElement("button");
  selBtn.type = "button";
  selBtn.className = "node-select-btn";
  selBtn.setAttribute("data-instance-id", name);
  selBtn.setAttribute("aria-describedby", getStatusDescriptionId(normStatus));
  selBtn.setAttribute("tabindex", "-1");
  if (isSelected) {
    selBtn.setAttribute("aria-current", "true");
  }

  selBtn.title = pn && pn !== name ? `${name} (${pn})` : name;

  const nameSpan = d.createElement("span");
  nameSpan.className = "inst-name";
  nameSpan.textContent = name;
  selBtn.appendChild(nameSpan);

  const flatPreview = Boolean(options.flatPreview || instance.flat_preview || instance.is_flat_preview);
  if (!flatPreview || (pn && pn !== name)) {
    const pnSpan = d.createElement("span");
    // "Bolt:1 (Bolt)" says the part number twice; keep it for screen readers only.
    const repeatsName = name.startsWith(pn) && /^([.:]\d+)?$/.test(name.slice(pn.length));
    pnSpan.className = repeatsName ? "part-number dim sr-only" : "part-number dim";
    pnSpan.textContent = `(${pn})`;
    selBtn.appendChild(pnSpan);
  }

  selCell.appendChild(selBtn);
  row.appendChild(selCell);

  // Status Badge cell
  const badgeCell = d.createElement("span");
  badgeCell.className = "node-cell node-cell-status";
  badgeCell.setAttribute("role", "gridcell");

  if (flatPreview && !isUnresolved) {
    const meshBadge = d.createElement("span");
    meshBadge.className = "status-badge badge-mesh pill";
    meshBadge.title = "Flat world-space mesh preview";
    meshBadge.setAttribute("data-status", "mesh");

    const meshLabel = d.createElement("span");
    meshLabel.className = "badge-label";
    meshLabel.textContent = "Mesh";
    meshBadge.appendChild(meshLabel);

    const meshSep = d.createElement("span");
    meshSep.className = "sr-only";
    meshSep.textContent = ": ";
    meshBadge.appendChild(meshSep);

    const meshDesc = d.createElement("span");
    meshDesc.className = "badge-desc sr-only";
    meshDesc.textContent = "Flat world-space mesh preview";
    meshBadge.appendChild(meshDesc);

    badgeCell.appendChild(meshBadge);
  } else {
    const badgeEl = createBadgeElement(normStatus, { ...options, includeDescription: true }, d);
    badgeCell.appendChild(badgeEl);
  }
  // Inline Browse recovery button for unresolved instances (inside status gridcell)
  let browseBtn = null;
  if (isUnresolved) {
    const browseLocaleOpts = {
      lang: options.lang,
      doc: doc || (typeof document !== "undefined" ? document : null),
    };
    browseBtn = d.createElement("button");
    browseBtn.type = "button";
    browseBtn.className = "inst-browse-btn";
    browseBtn.setAttribute("tabindex", "-1");
    browseBtn.setAttribute("data-instance-id", name);
    browseBtn.setAttribute("data-part-number", pn);
    browseBtn.setAttribute(
      "aria-label",
      t("assembly.browseMissingPartAria", { part: pn || name }, browseLocaleOpts),
    );
    browseBtn.title = t("assembly.browseMissingPartTitle", {}, browseLocaleOpts);
    browseBtn.textContent = t("assembly.browse", {}, browseLocaleOpts);
    badgeCell.appendChild(browseBtn);
  } else {
    badgeCell.setAttribute("tabindex", "-1");
    badgeCell.setAttribute("data-instance-id", name);
  }
  row.appendChild(badgeCell);

  node.appendChild(row);
  return { row: node, visBtn, isoBtn, selBtn, browseBtn, statusCell: badgeCell };
}

export function createTreeNodeElement(instance, options = {}, doc = null) {
  return _createTreeNodeParts(instance, options, doc).row;
}

/**
 * Creates the Coordinate Transform Table DOM element.
 *
 * @param {number[]} transform
 * @param {any} [doc=null]
 * @param {boolean} [isIdentity=false]
 * @returns {any}
 */
function createQuaternionTableElement(transform, doc = null) {
  const d = resolveDocument(doc);
  const table = d.createElement("table");
  table.className = "transform-table";
  table.setAttribute("aria-label", "Quaternion orientation table");

  const thead = d.createElement("thead");
  const hrow = d.createElement("tr");
  const th = d.createElement("th");
  th.setAttribute("colspan", "4");
  th.textContent = "Quaternion (w-first)";
  hrow.appendChild(th);
  thead.appendChild(hrow);
  table.appendChild(thead);

  const tbody = d.createElement("tbody");
  const t = Array.isArray(transform) && transform.length >= 7
    ? transform
    : [0, 0, 0, 1, 0, 0, 0];

  function addPairRow(k1, v1, k2, v2) {
    const tr = d.createElement("tr");
    const td1 = d.createElement("td");
    td1.innerHTML = k1;
    tr.appendChild(td1);
    const td2 = d.createElement("td");
    const c1 = d.createElement("code");
    c1.textContent = formatCoordinate(v1);
    td2.appendChild(c1);
    tr.appendChild(td2);
    const td3 = d.createElement("td");
    td3.innerHTML = k2;
    tr.appendChild(td3);
    const td4 = d.createElement("td");
    const c2 = d.createElement("code");
    c2.textContent = formatCoordinate(v2);
    td4.appendChild(c2);
    tr.appendChild(td4);
    tbody.appendChild(tr);
  }

  addPairRow("Q<sub>w</sub>", t[3], "Q<sub>x</sub>", t[4]);
  addPairRow("Q<sub>y</sub>", t[5], "Q<sub>z</sub>", t[6]);
  table.appendChild(tbody);
  return table;
}

export function createTransformTableElement(transform, doc = null, isIdentity = false) {
  const d = resolveDocument(doc);
  const table = d.createElement("table");
  table.className = "transform-table";
  table.setAttribute("aria-label", isIdentity ? "Identity coordinates table" : "Spatial coordinates table");

  const caption = d.createElement("caption");
  caption.className = "sr";
  caption.textContent = isIdentity ? "Identity coordinates" : "Spatial coordinates";
  table.appendChild(caption);

  const thead = d.createElement("thead");
  const hrow = d.createElement("tr");

  const th1 = d.createElement("th");
  th1.setAttribute("colspan", "2");
  th1.setAttribute("scope", "colgroup");
  th1.textContent = "Translation (mm)";
  hrow.appendChild(th1);

  const th2 = d.createElement("th");
  th2.setAttribute("colspan", "2");
  th2.setAttribute("scope", "colgroup");
  th2.textContent = "Rotation (deg)";
  hrow.appendChild(th2);

  thead.appendChild(hrow);
  table.appendChild(thead);

  const tbody = d.createElement("tbody");

  const t = Array.isArray(transform) && transform.length >= 7
    ? transform
    : [0, 0, 0, 1, 0, 0, 0];
  const tx = t[0];
  const ty = t[1];
  const tz = t[2];
  const euler = computeEulerDegrees([t[3], t[4], t[5], t[6]]);

  function addRow(axis, tVal, rotDeg) {
    const tr = d.createElement("tr");

    const td1 = d.createElement("th");
    td1.setAttribute("scope", "row");
    td1.textContent = axis;
    tr.appendChild(td1);

    const td2 = d.createElement("td");
    const c1 = d.createElement("code");
    c1.textContent = `${formatCoordinate(tVal)} mm`;
    td2.appendChild(c1);
    tr.appendChild(td2);

    const td3 = d.createElement("th");
    td3.setAttribute("scope", "row");
    td3.textContent = axis;
    tr.appendChild(td3);

    const td4 = d.createElement("td");
    const c2 = d.createElement("code");
    c2.textContent = `${formatCoordinate(rotDeg, 1)}°`;
    td4.appendChild(c2);
    tr.appendChild(td4);

    tbody.appendChild(tr);
  }

  addRow("X", tx, euler.x);
  addRow("Y", ty, euler.y);
  addRow("Z", tz, euler.z);

  table.appendChild(tbody);
  return table;
}

/**
 * Creates the Instance Inspector panel DOM element.
 *
 * @param {Object} instance - ProductInstanceRecord
 * @param {Object} [options={}]
 * @param {any} [doc=null]
 * @returns {any}
 */
export function createInspectorElement(instance, options = {}, doc = null) {
  const d = resolveDocument(doc);
  const container = d.createElement("div");
  container.className = "inspector-card";

  if (!instance) {
    const empty = d.createElement("div");
    empty.className = "inspector-empty";
    const p = d.createElement("p");
    p.className = "dim";
    p.textContent = "Select a part in the tree to view its position and orientation.";
    empty.appendChild(p);
    container.appendChild(empty);
    return container;
  }

  const name = instance.instance_name || "Unknown Instance";
  const pn = instance.part_number || "—";
  const normStatus = normalizeStatus(instance.placement_status);
  const flatPreview = Boolean(options.flatPreview || instance.flat_preview || instance.is_flat_preview);
  const hasVertices = Number.isFinite(instance.vertex_count);
  const hasTriangles = Number.isFinite(instance.triangle_count);
  const statusLabel = (BADGE_CONFIG[normStatus] || BADGE_CONFIG[STATUS_PLACED]).label;
  const rule = instance.pairing_rule || "triple";
  const tag = instance.object_tag !== undefined && instance.object_tag !== null
    ? `0x${instance.object_tag.toString(16)} (${instance.object_tag})`
    : null;
  const detail = instance.classification_detail || options.classificationDetail || "";

  const content = d.createElement("div");
  content.className = "inspector-content";
  content.setAttribute("data-instance-id", name);

  // Header
  const header = d.createElement("div");
  header.className = "inspector-header";
  const title = d.createElement("h3");
  title.className = "inspector-title";
  title.textContent = name;
  header.appendChild(title);
  if (flatPreview) {
    const meshBadge = d.createElement("span");
    meshBadge.className = "status-badge badge-mesh pill";
    meshBadge.title = "Flat world-space mesh preview";
    meshBadge.setAttribute("data-status", "mesh");
    meshBadge.textContent = "Mesh";
    header.appendChild(meshBadge);
  } else {
    header.appendChild(createBadgeElement(normStatus, { includeDescription: true }, d));
  }
  content.appendChild(header);

  // Key-value grid (plain CAD summary)
  const kv = d.createElement("div");
  kv.className = "inspector-kv";

  function appendKvRow(parent, k, v, isCode = false) {
    const row = d.createElement("div");
    row.className = "kv-row";
    const keyEl = d.createElement("span");
    keyEl.className = "kv-key";
    keyEl.textContent = k;
    const valEl = d.createElement("span");
    valEl.className = "kv-val";
    if (isCode) {
      const code = d.createElement("code");
      code.textContent = v;
      valEl.appendChild(code);
    } else {
      valEl.textContent = v;
    }
    row.appendChild(keyEl);
    row.appendChild(valEl);
    parent.appendChild(row);
  }

  const instSummary = options.summary || null;
  const instMassProps =
    options.massProperties ||
    (instSummary && instSummary.mass_properties) ||
    null;
  const instBbox =
    options.boundingBox ||
    (instSummary && instSummary.bounding_box) ||
    null;
  const fallbackMetrics = !instMassProps ? options.metrics || instance.geometry_metrics || null : null;
  const fallbackLoading = !instMassProps && Boolean(options.metricsLoading);
  const unit = options.unit || DEFAULT_UNIT;
  const densityGcm3 =
    typeof options.densityGcm3 === "number" && Number.isFinite(options.densityGcm3)
      ? options.densityGcm3
      : DEFAULT_DENSITY_GCM3;

  function appendMassPropertiesSection(parent, resolvedTransform) {
    if (!instMassProps && !instBbox && !fallbackMetrics && !fallbackLoading) {
      return;
    }
    const massSection = d.createElement("div");
    massSection.className = "inspector-section inspector-mass-section";
    const massTitle = d.createElement("div");
    massTitle.className = "section-title";
    massTitle.textContent = "Geometric & mass properties";
    massSection.appendChild(massTitle);

    if (fallbackLoading && !fallbackMetrics) {
      const p = d.createElement("p");
      p.className = "dim";
      p.textContent = "Computing geometric properties…";
      massSection.appendChild(p);
      parent.appendChild(massSection);
      return;
    }

    const massKv = d.createElement("div");
    massKv.className = "inspector-kv";
    let noticeText = null;

    if (instMassProps) {
      if (instBbox) {
        appendKvRow(massKv, "Extents", formatExtents(instBbox, unit), true);
      }
      appendKvRow(massKv, "Surface area", formatArea(instMassProps.surface_area, unit), true);
      if (instMassProps.volume_valid && typeof instMassProps.volume === "number") {
        appendKvRow(massKv, "Volume", formatVolume(instMassProps.volume, unit), true);
        if (Array.isArray(instMassProps.centroid)) {
          appendKvRow(massKv, "Local CoG", formatPoint(instMassProps.centroid, unit), true);
          const worldCog = transformPointByCatiaTuple(
            instMassProps.centroid,
            resolvedTransform || [0, 0, 0, 1, 0, 0, 0],
          );
          appendKvRow(massKv, "World CoG", formatPoint(worldCog, unit), true);
        }
        const massG = computeMassGrams(instMassProps.volume, densityGcm3);
        appendKvRow(massKv, "Mass", formatMass(massG), true);
      } else {
        appendKvRow(massKv, "Volume", "—", true);
        appendKvRow(massKv, "Mass", "—", true);
        noticeText = formatInvalidVolumeNotice(instMassProps.volume_invalid_reason);
      }
    } else if (fallbackMetrics) {
      const fallbackBbox = instBbox || resolveFallbackBbox(fallbackMetrics);
      if (fallbackBbox) {
        appendKvRow(massKv, "Extents", formatExtents(fallbackBbox, unit), true);
      }
      appendKvRow(massKv, "Surface area", formatArea(fallbackMetrics.surfaceArea, unit), true);
      appendKvRow(massKv, "Volume", "—", true);
      appendKvRow(massKv, "Mass", "—", true);
      noticeText = formatInvalidVolumeNotice(resolveFallbackVolumeReason(fallbackMetrics));
    } else if (instBbox) {
      appendKvRow(massKv, "Extents", formatExtents(instBbox, unit), true);
    }

    massSection.appendChild(massKv);

    if (noticeText) {
      const notice = d.createElement("div");
      notice.className = "inspector-notice warn";
      const desc = d.createElement("p");
      desc.textContent = noticeText;
      notice.appendChild(desc);
      massSection.appendChild(notice);
    }

    parent.appendChild(massSection);
  }

  if (flatPreview) {
    appendKvRow(kv, "Part Number", pn, true);
    appendKvRow(kv, "Mode", "Flat mesh preview (world-space geometry)", false);
    if (Number.isFinite(instance.vertex_count) && Number.isFinite(instance.triangle_count)) {
      const vStr = Number(instance.vertex_count).toLocaleString("en-US");
      const tStr = Number(instance.triangle_count).toLocaleString("en-US");
      appendKvRow(kv, "Geometry", `${vStr} vertices · ${tStr} triangles`, true);
    }
    content.appendChild(kv);

    appendMassPropertiesSection(content, [0, 0, 0, 1, 0, 0, 0]);

    const notice = d.createElement("div");
    notice.className = "inspector-notice flat-preview-notice";
    const p = d.createElement("p");
    p.textContent = instance.preview_note || options.previewNote || DEFAULT_FLAT_PREVIEW_NOTE;
    notice.appendChild(p);
    content.appendChild(notice);

    container.appendChild(content);
    return container;
  }

  appendKvRow(kv, "Part Number", pn, true);
  if (hasVertices) appendKvRow(kv, "Mesh Vertices", instance.vertex_count.toLocaleString("en-US"), true);
  if (hasTriangles) appendKvRow(kv, "Mesh Triangles", instance.triangle_count.toLocaleString("en-US"), true);
  appendKvRow(kv, "Placement", statusLabel, false);
  content.appendChild(kv);

  // Section
  const section = d.createElement("div");
  section.className = "inspector-section";
  const secTitle = d.createElement("div");
  secTitle.className = "section-title";
  secTitle.textContent = "Position & orientation";
  section.appendChild(secTitle);

  let resolvedTransform = null;
  const techNotes = [];

  // Notice / Transform Table
  if (normStatus === STATUS_UNDECODABLE) {
    const notice = d.createElement("div");
    notice.className = "inspector-notice bad";
    const nt = d.createElement("div");
    nt.className = "notice-title";
    const str = d.createElement("strong");
    str.textContent = "Placement unavailable";
    nt.appendChild(str);
    notice.appendChild(nt);

    const desc = d.createElement("p");
    desc.textContent = "The position of this part could not be read from the file. It is hidden from the 3D view rather than placed at the origin.";
    notice.appendChild(desc);

    techNotes.push({ className: "dim", text: "Transform unresolvable from binary records. Anti-masking invariant strictly enforced." });
    if (detail) {
      techNotes.push({ className: "notice-detail dim", text: detail });
    }
    section.appendChild(notice);
  } else if (normStatus === STATUS_UNRESOLVED) {
    const notice = d.createElement("div");
    notice.className = "inspector-notice warn";
    const nt = d.createElement("div");
    nt.className = "notice-title";
    const str = d.createElement("strong");
    str.textContent = "Missing part file";
    nt.appendChild(str);
    notice.appendChild(nt);

    const desc = d.createElement("p");
    desc.textContent = "The .CATPart file for this component was not included. It remains listed in the assembly tree, but its 3D shape is not available.";
    notice.appendChild(desc);

    if (detail) {
      techNotes.push({ className: "notice-detail dim", text: detail });
    }
    section.appendChild(notice);
  } else if (normStatus === STATUS_IDENTITY) {
    const notice = d.createElement("div");
    notice.className = "inspector-notice info";
    const nt = d.createElement("div");
    nt.className = "notice-title";
    const str = d.createElement("strong");
    str.textContent = "Placed at origin";
    nt.appendChild(str);
    notice.appendChild(nt);

    const desc = d.createElement("p");
    desc.textContent = "No separate position was stored for this part, so it is placed at the assembly origin (0, 0, 0).";
    notice.appendChild(desc);

    techNotes.push({ className: "dim", text: "No _Position transform declared in CATProduct pool. Placed at canonical identity origin." });
    section.appendChild(notice);

    resolvedTransform = [0, 0, 0, 1, 0, 0, 0];
    section.appendChild(createTransformTableElement(resolvedTransform, d, true));
  } else {
    // STATUS_PLACED
    resolvedTransform = Array.isArray(instance.transform) && instance.transform.length >= 7
      ? instance.transform
      : [0, 0, 0, 1, 0, 0, 0];
    section.appendChild(createTransformTableElement(resolvedTransform, d, false));
  }

  content.appendChild(section);

  // Unified Geometric & mass properties section (summary.mass_properties or fallback metrics)
  if (normStatus === STATUS_PLACED || normStatus === STATUS_IDENTITY) {
    appendMassPropertiesSection(content, resolvedTransform);
  }

  // Collapsible Technical details (Pairing Rule, Classification, Object Tag, Quaternion, diagnostics)
  const techDetails = d.createElement("details");
  techDetails.className = "tech-details";
  const techSummary = d.createElement("summary");
  techSummary.textContent = "Technical details";
  techDetails.appendChild(techSummary);

  const techBody = d.createElement("div");
  techBody.className = "tech-details-body";
  for (const note of techNotes) {
    const p = d.createElement("p");
    p.className = note.className;
    p.textContent = note.text;
    techBody.appendChild(p);
  }
  const techKv = d.createElement("div");
  techKv.className = "inspector-kv";
  appendKvRow(techKv, "Pairing Rule", rule, true);
  appendKvRow(techKv, "Classification", normStatus, true);
  if (tag) appendKvRow(techKv, "Object Tag", tag, true);
  techBody.appendChild(techKv);

  if (resolvedTransform) {
    techBody.appendChild(createQuaternionTableElement(resolvedTransform, d));
  }

  techDetails.appendChild(techBody);
  content.appendChild(techDetails);

  container.appendChild(content);
  return container;
}

/**
 * Creates the Summary Bar DOM element.
 *
 * @param {Object} counts
 * @param {any} [doc=null]
 * @returns {any}
 */
export function createSummaryBarElement(counts = {}, doc = null, options = {}) {
  const d = resolveDocument(doc);
  const bar = d.createElement("div");
  bar.className = "assembly-summary-bar";

  const total = Number(counts.total || 0);
  if (counts.flatPreview || options.flatPreview) {
    const chip = d.createElement("div");
    chip.className = "summary-chip summary-flat-preview";
    chip.title = "Flat mesh preview (world-space geometry)";
    const v = d.createElement("span");
    v.className = "chip-val";
    v.textContent = String(total);
    const l = d.createElement("span");
    l.className = "chip-label";
    l.textContent = `part${total === 1 ? "" : "s"} · Flat mesh preview`;
    chip.appendChild(v);
    chip.appendChild(l);
    bar.appendChild(chip);
    return bar;
  }

  bar.setAttribute("role", "group");
  bar.setAttribute("aria-label", "Filter parts by placement status");

  const activeStatuses =
    options.activeStatuses instanceof Set
      ? options.activeStatuses
      : new Set(Array.isArray(options.activeStatuses) ? options.activeStatuses : []);

  const placed = Number(counts.placed || 0);
  const identity = Number(counts.identity || 0);
  const unresolved = Number(counts.unresolved || 0);
  const undecodable = Number(counts.undecodable || 0);

  function makeChip(label, val, classes, tooltip, filterStatus) {
    const chip = d.createElement("button");
    chip.type = "button";
    chip.className = `summary-chip ${classes}`;
    chip.title = tooltip;
    chip.setAttribute("data-status-filter", filterStatus);
    if (filterStatus === "all") {
      if (activeStatuses.size > 0) {
        chip.classList.add("has-active-filters");
      }
    } else {
      const pressed = activeStatuses.has(filterStatus);
      chip.setAttribute("aria-pressed", String(pressed));
      if (pressed) {
        chip.classList.add("is-active");
      }
    }
    const l = d.createElement("span");
    l.className = "chip-label";
    l.textContent = label;
    chip.appendChild(l);
    if (val !== null && val !== undefined) {
      const v = d.createElement("span");
      v.className = "chip-val";
      v.textContent = String(val);
      chip.appendChild(v);
    }
    const sep = d.createElement("span");
    sep.className = "sr-only";
    sep.textContent = " — ";
    const desc = d.createElement("span");
    desc.className = "chip-desc sr-only";
    desc.textContent = tooltip;
    chip.appendChild(sep);
    chip.appendChild(desc);
    return chip;
  }

  bar.appendChild(makeChip("Total", total, "summary-total", "Total declared instances", "all"));
  bar.appendChild(makeChip("Placed", placed, "summary-placed pill good badge-placed", "Parts placed with a 3D position", STATUS_PLACED));
  bar.appendChild(makeChip("Identity", identity, "summary-identity pill neutral badge-identity", "Parts placed at the assembly origin", STATUS_IDENTITY));
  bar.appendChild(makeChip("Unresolved", unresolved, "summary-unresolved pill warn badge-unresolved", "Part files missing from the loaded files", STATUS_UNRESOLVED));
  bar.appendChild(makeChip("Undecodable", undecodable, "summary-undecodable pill bad badge-undecodable", "Parts whose position could not be read (hidden instead of placed at origin)", STATUS_UNDECODABLE));

  return bar;
}

function hasClassName(el, cls) {
  if (!el) return false;
  if (el.classList && typeof el.classList.contains === "function") {
    return el.classList.contains(cls);
  }
  if (typeof el.className === "string") {
    return el.className.split(/\s+/).includes(cls);
  }
  return false;
}

function isDescendantOf(node, ancestor) {
  if (!node || !ancestor) return false;
  if (typeof ancestor.contains === "function") {
    return ancestor.contains(node);
  }
  let cur = node;
  while (cur) {
    if (cur === ancestor) return true;
    cur = cur.parentNode || cur.parentElement || null;
  }
  return false;
}

/**
 * Formats display values and optional exclusion notice for the assembly mass
 * rollup strip.
 *
 * @param {Object|null|undefined} rollup
 * @param {string} unit
 * @param {number} densityGcm3
 * @returns {{ surfaceArea: string, totalVolume: string, worldCog: string, totalMass: string, excludedText: string|null }}
 */
function formatMassRollupValues(rollup, unit, densityGcm3) {
  const hasSolids = Boolean(rollup && rollup.includedSolidCount > 0);
  const excludedParts = [];
  if (rollup) {
    if (rollup.excludedUnresolved > 0) excludedParts.push(`${rollup.excludedUnresolved} unresolved`);
    if (rollup.excludedUndecodable > 0) excludedParts.push(`${rollup.excludedUndecodable} undecodable`);
    if (rollup.excludedOpenShell > 0) excludedParts.push(`${rollup.excludedOpenShell} open-shell`);
    if (rollup.excludedUnavailable > 0) excludedParts.push(`${rollup.excludedUnavailable} without mass data`);
  }
  return {
    surfaceArea:
      rollup && rollup.totalSurfaceArea !== null ? formatArea(rollup.totalSurfaceArea, unit) : "—",
    totalVolume: hasSolids ? formatVolume(rollup.totalVolume, unit) : "—",
    worldCog: hasSolids && rollup.worldCentroid ? formatPoint(rollup.worldCentroid, unit) : "—",
    totalMass: hasSolids ? formatMass(computeMassGrams(rollup.totalVolume, densityGcm3)) : "—",
    excludedText:
      excludedParts.length > 0 ? `Excluded from volume/mass: ${excludedParts.join(", ")}` : null,
  };
}

/**
 * Patches an existing Assembly Mass Rollup DOM structure in place so focused
 * controls (unit buttons and material select) remain mounted across updates.
 *
 * @param {Object} dom
 * @param {Object|null|undefined} rollup
 * @param {Object} [options={}]
 */
function patchAssemblyMassRollupDom(dom, rollup, options = {}) {
  const unit = options.unit || DEFAULT_UNIT;
  const materialId = options.materialId || DEFAULT_MATERIAL_ID;
  const densityGcm3 =
    typeof options.densityGcm3 === "number" && Number.isFinite(options.densityGcm3)
      ? options.densityGcm3
      : DEFAULT_DENSITY_GCM3;

  if (dom.strip && dom.strip._massRollupHandlers) {
    if (typeof options.onUnitChange === "function") {
      dom.strip._massRollupHandlers.onUnitChange = options.onUnitChange;
    }
    if (typeof options.onMaterialChange === "function") {
      dom.strip._massRollupHandlers.onMaterialChange = options.onMaterialChange;
    }
  }

  for (const entry of dom.unitButtons) {
    const isActive = entry.unit === unit;
    entry.btn.className = isActive ? "unit-btn active" : "unit-btn";
    entry.btn.setAttribute("aria-pressed", isActive ? "true" : "false");
  }

  dom.materialSelect.value = materialId;
  for (const entry of dom.materialOptions) {
    entry.opt.selected = entry.id === materialId;
  }

  const values = formatMassRollupValues(rollup, unit, densityGcm3);
  dom.metrics.surfaceAreaDd.textContent = values.surfaceArea;
  dom.metrics.totalVolumeDd.textContent = values.totalVolume;
  dom.metrics.worldCogDd.textContent = values.worldCog;
  dom.metrics.totalMassDd.textContent = values.totalMass;

  if (values.excludedText) {
    if (!dom.excludedNote) {
      const note = dom.doc.createElement("div");
      note.className = "assembly-mass-excluded";
      dom.excludedNote = note;
    }
    dom.excludedNote.textContent = values.excludedText;
    if (dom.excludedNote.parentNode !== dom.strip) {
      dom.strip.appendChild(dom.excludedNote);
    }
  } else if (dom.excludedNote && dom.excludedNote.parentNode === dom.strip) {
    if (typeof dom.strip.removeChild === "function") {
      dom.strip.removeChild(dom.excludedNote);
    } else if (typeof dom.excludedNote.remove === "function") {
      dom.excludedNote.remove();
    }
  }
}

/**
 * Builds the Assembly Mass Rollup strip and returns both the root element and
 * cached node references for subsequent in-place patching.
 *
 * @param {Object} rollup
 * @param {Object} [options={}]
 * @param {any} [doc=null]
 * @returns {Object}
 */
function createAssemblyMassRollupDom(rollup, options = {}, doc = null) {
  const d = resolveDocument(doc);

  const strip = d.createElement("div");
  strip.className = "assembly-mass-rollup";
  strip._massRollupHandlers = {
    onUnitChange: typeof options.onUnitChange === "function" ? options.onUnitChange : null,
    onMaterialChange: typeof options.onMaterialChange === "function" ? options.onMaterialChange : null,
  };

  const head = d.createElement("div");
  head.className = "assembly-mass-head";

  const title = d.createElement("span");
  title.className = "assembly-mass-title";
  title.textContent = "Assembly mass rollup";
  head.appendChild(title);

  const controls = d.createElement("div");
  controls.className = "assembly-mass-controls";

  const unitGroup = d.createElement("div");
  unitGroup.className = "unit-toggle unit-toggle-compact";
  unitGroup.setAttribute("role", "group");
  unitGroup.setAttribute("aria-label", "Assembly mass unit");
  const unitButtons = [];
  for (const u of ["mm", "cm", "in"]) {
    const btn = d.createElement("button");
    btn.type = "button";
    btn.setAttribute("data-unit", u);
    btn.textContent = u;
    btn.addEventListener("click", () => {
      if (typeof strip._massRollupHandlers?.onUnitChange === "function") {
        strip._massRollupHandlers.onUnitChange(u);
      }
    });
    unitGroup.appendChild(btn);
    unitButtons.push({ unit: u, btn });
  }
  controls.appendChild(unitGroup);

  const matSelect = d.createElement("select");
  matSelect.className = "assembly-mass-select";
  matSelect.setAttribute("aria-label", "Assembly material preset");
  const materialOptions = [];
  for (const preset of MATERIAL_PRESETS) {
    if (preset.id === "custom") continue;
    const opt = d.createElement("option");
    opt.value = preset.id;
    opt.textContent = `${preset.label} (${preset.densityGcm3.toFixed(2)} g/cm³)`;
    matSelect.appendChild(opt);
    materialOptions.push({ id: preset.id, opt });
  }
  matSelect.addEventListener("change", (ev) => {
    const p = getMaterialPreset(ev.target.value);
    if (p && typeof p.densityGcm3 === "number" && typeof strip._massRollupHandlers?.onMaterialChange === "function") {
      strip._massRollupHandlers.onMaterialChange(p.id, p.densityGcm3);
    }
  });
  controls.appendChild(matSelect);
  head.appendChild(controls);
  strip.appendChild(head);

  const dl = d.createElement("dl");
  dl.className = "assembly-mass-grid";

  function addMetric(label, emphasis = false) {
    const row = d.createElement("div");
    row.className = emphasis ? "mass-row mass-row-total" : "mass-row";
    const dt = d.createElement("dt");
    dt.textContent = label;
    const dd = d.createElement("dd");
    row.appendChild(dt);
    row.appendChild(dd);
    dl.appendChild(row);
    return dd;
  }

  const metrics = {
    surfaceAreaDd: addMetric("Surface area"),
    totalVolumeDd: addMetric("Total volume"),
    worldCogDd: addMetric("World CoG"),
    totalMassDd: addMetric("Total mass", true),
  };
  strip.appendChild(dl);

  const dom = {
    strip,
    unitButtons,
    materialSelect: matSelect,
    materialOptions,
    metrics,
    excludedNote: null,
    doc: d,
  };
  patchAssemblyMassRollupDom(dom, rollup, options);
  return dom;
}

/**
 * Creates the Assembly Mass Rollup strip DOM element displayed next to the
 * Summary Bar in Assembly mode.
 *
 * @param {Object} rollup - Result of computeAssemblyMassRollup(...)
 * @param {Object} [options={}]
 * @param {string} [options.unit="mm"]
 * @param {string} [options.materialId="aluminum-6061"]
 * @param {number} [options.densityGcm3=2.7]
 * @param {(unit: string) => void} [options.onUnitChange]
 * @param {(materialId: string, density: number) => void} [options.onMaterialChange]
 * @param {any} [doc=null]
 * @returns {any}
 */
export function createAssemblyMassRollupElement(rollup, options = {}, doc = null) {
  return createAssemblyMassRollupDom(rollup, options, doc).strip;
}

/**
 * True when adding files to an open assembly left every instance tally as it was,
 * so the files supplied no missing part and replaced no part's decode outcome.
 *
 * @param {Object} before - assembly tallies before the files were added
 * @param {Object} after - assembly tallies after the reload
 * @returns {boolean}
 */
export function addedFilesChangedNothing(before, after) {
  return ["placedInstances", "identityInstances", "unresolvedInstances", "undecodableInstances"].every(
    (key) => Number(before?.[key] || 0) === Number(after?.[key] || 0),
  );
}

/**
 * Creates the Missing parts recovery banner DOM elements.
 *
 * @param {string[]|number} missingPartNames
 * @param {any} [doc=null]
 * @returns {{ messageEl: any, actionsEl: any, addBtn: any, folderBtn: any, count: number }}
 */
export function createMissingPartsBannerElement(missingPartNames = [], doc = null) {
  const d = resolveDocument(doc);
  const count = Array.isArray(missingPartNames)
    ? missingPartNames.length
    : Math.max(0, Number(missingPartNames) || 0);

  const messageEl = d.createElement("p");
  messageEl.className = "missing-parts-msg";
  messageEl.textContent = `${count} missing part${count === 1 ? "" : "s"} not in catalog`;

  const actionsEl = d.createElement("div");
  actionsEl.className = "missing-parts-actions";

  const addBtn = d.createElement("button");
  addBtn.type = "button";
  addBtn.className = "missing-parts-add-btn";
  addBtn.textContent = "Add missing files";
  actionsEl.appendChild(addBtn);

  const folderBtn = d.createElement("button");
  folderBtn.type = "button";
  folderBtn.className = "missing-parts-folder-btn";
  folderBtn.textContent = "Select folder";
  actionsEl.appendChild(folderBtn);

  return { messageEl, actionsEl, addBtn, folderBtn, count };
}

// --- 6. AssemblyUI Orchestration Controller ----------------------------------

/**
 * Interactive Assembly UI and Classification Tree Controller.
 *
 * Coordinates:
 * - Hierarchical instance tree view with real-time status badges
 * - Anti-omission guarantee: Unresolved parts are never omitted from tree
 * - Anti-masking invariant: Undecodable placements never defaulted to origin identity
 * - Interactive visibility toggle and instance isolation
 * - Instance Inspector panel with 7-tuple translation and w-first quaternion
 * - Exploded view slider (lambda in [0.0, 3.0])
 * - Multi-product root switcher dropdown
 */
export class AssemblyUI {
  /**
   * @param {Object} [options={}]
   * @param {HTMLElement|any} [options.treeContainer] - Container for the assembly tree
   * @param {HTMLElement|any} [options.inspectorContainer] - Container for the instance inspector
   * @param {HTMLElement|any} [options.summaryContainer] - Container for the summary bar
   * @param {HTMLElement|any} [options.toolbarContainer] - Container for exploded view controls
   * @param {HTMLElement|any} [options.switcherContainer] - Container for assembly switcher dropdown
   * @param {any} [options.scene=null] - AssemblyScene instance (site/viewer/assembly_scene.js)
   * @param {any} [options.catalog=null] - VirtualFileCatalog instance (site/viewer/catalog.js)
   * @param {any} [options.document=null] - Document implementation (defaults to window.document or mock)
   * @param {(record: any, el: any) => void} [options.onSelectInstance]
   * @param {(instanceId: string, visible: boolean) => void} [options.onToggleVisibility]
   * @param {(instanceId: string, isIsolated: boolean) => void} [options.onIsolateInstance]
   * @param {(scale: number) => void} [options.onExplodeChange]
   * @param {(product: any) => void} [options.onSwitchProduct]
   */
  constructor(options = {}) {
    this.options = options;
    this.doc = resolveDocument(options.document);

    this.treeContainer = options.treeContainer || null;
    this.inspectorContainer = options.inspectorContainer || null;
    this.summaryContainer = options.summaryContainer || null;
    this.massRollupContainer = options.massRollupContainer || null;
    this.missingBannerContainer = options.missingBannerContainer || null;
    this.hiddenSelectionBanner = options.hiddenSelectionBanner || null;
    this.searchInput = options.searchInput || null;
    this.searchClearBtn = options.searchClearBtn || null;
    this.searchCountEl = options.searchCountEl || null;
    this.actionsContainer = options.actionsContainer || null;
    this.toolbarContainer = options.toolbarContainer || null;
    // The page's own wording ("Separar" on the Spanish page), read before
    // setupToolbar() replaces the static controls.
    this.explodeLabel =
      this.toolbarContainer?.querySelector?.("label")?.textContent?.trim() || "Explode";
    this.switcherContainer = options.switcherContainer || null;

    this.scene = options.scene || null;
    this.catalog = options.catalog || null;

    /** @type {Object|null} Active ProductStructureDocument */
    this.currentDocument = null;

    /** @type {boolean} Whether the active document is a flat mesh preview */
    this.isFlatPreview = false;

    /** @type {Map<string, Object>} instanceName -> ProductInstanceRecord */
    this.instanceMap = new Map();

    /** @type {Map<string, boolean>} instanceName -> isVisible */
    this.visibilityMap = new Map();

    /** @type {Map<string, { row: any, visBtn: any, isoBtn: any, selBtn: any, browseBtn: any, buttons: any[], index: number }>} instanceName -> cached row elements */
    this.rowCache = new Map();

    /** @type {Array<{ row: any, visBtn: any, isoBtn: any, selBtn: any, browseBtn: any, buttons: any[], index: number }>} Cached rows in DOM order */
    this._orderedRows = [];

    /** @type {string|null} ID of currently isolated instance */
    this.isolatedInstanceId = null;

    /** @type {string|null} ID of currently selected instance */
    this.selectedInstanceId = null;

    /** @type {boolean} Whether Ghost Others transparency mode is active */
    this.ghostOthersActive = false;

    /** @type {number} Current exploded view scale */
    this.explodedScale = 0.0;

    /** @type {any[]} List of available product entries for switcher */
    this.productsList = [];

    /** @type {string} Active display unit for assembly mass properties */
    this.massUnit = DEFAULT_UNIT;
    this.onUnitChange = typeof options.onUnitChange === "function" ? options.onUnitChange : null;

    /** @type {string} Active material preset id for assembly mass properties */
    this.massMaterialId = DEFAULT_MATERIAL_ID;

    /** @type {number} Active material density (g/cm3) for assembly mass properties */
    this.massDensityGcm3 = DEFAULT_DENSITY_GCM3;

    /** @type {Object|null} Latest computed assembly mass rollup */
    this.lastMassRollup = null;

    /** @type {string} Active text search query */
    this.searchQuery = this.searchInput ? String(this.searchInput.value || "") : "";

    /** @type {Set<string>} Active placement status filter values */
    this.activeStatusFilters = new Set();

    // Internal DOM references created during render
    this.treeListEl = null;
    this._activeGridButton = null;
    this._summaryChipButtons = new Map();
    this._emptyStateEl = null;
    this._emptySummaryEl = null;
    this._emptyClearBtnEl = null;
    this._hiddenBannerDom = null;
    this.sliderInputEl = null;
    this.sliderValEl = null;
    this.switcherSelectEl = null;
    this.showAllBtnEl = null;
    this.hideOthersBtnEl = null;
    this.ghostOthersBtnEl = null;
    this.exportCsvBtnEl = null;
    this.exportJsonBtnEl = null;
    this._actionsBound = false;
    this._massRollupDom = null;

    if (this.actionsContainer) {
      this.setupActionBar();
    }
    this._bindSearchControls();
  }

  /**
   * Sets the active AssemblyScene instance.
   *
   * @param {any} scene
   * @returns {this}
   */
  setScene(scene) {
    this.scene = scene;
    return this;
  }

  /**
   * Sets the active VirtualFileCatalog instance.
   *
   * @param {any} catalog
   * @returns {this}
   */
  setCatalog(catalog) {
    this.catalog = catalog;
    return this;
  }

  /**
   * Loads and renders an assembly from a ProductStructureDocument.
   *
   * @param {Object} productDoc - Decoded product structure document
   * @param {any} [catalog=null] - VirtualFileCatalog instance
   * @param {Object} [options={}]
   * @returns {this}
   */
  setAssembly(productDoc, catalog = null, options = {}) {
    if (!productDoc) {
      this.clear();
      return this;
    }

    this.currentDocument = productDoc;
    this.isFlatPreview = Boolean(options.flatPreview) || isFlatPreviewDocument(productDoc);
    if (catalog) this.catalog = catalog;

    this.instanceMap.clear();
    this.visibilityMap.clear();
    this.rowCache.clear();
    this._orderedRows = [];
    this.isolatedInstanceId = null;
    this.selectedInstanceId = null;
    this.ghostOthersActive = false;
    this.activeStatusFilters.clear();
    this._hideHiddenSelectionBanner();
    if (this.scene && typeof this.scene.clearGhosting === "function") {
      this.scene.clearGhosting();
    }

    const instances = Array.isArray(productDoc.instances) ? productDoc.instances : [];

    // Compute classification tallies
    let placedCount = 0;
    let identityCount = 0;
    let unresolvedCount = 0;
    let undecodableCount = 0;

    for (const inst of instances) {
      const name = String(inst.instance_name);
      let status = normalizeStatus(inst.placement_status);

      // Cross-check with catalog: if part cannot be resolved, ensure marked unresolved
      if (this.catalog && typeof this.catalog.resolvePart === "function" && inst.part_number) {
        const resolved = this.catalog.resolvePart(inst.part_number);
        if (!resolved) {
          status = STATUS_UNRESOLVED;
        }
      }

      const node = this.scene?.getInstance?.(name)?.userData;
      const notDrawn =
        !!node &&
        node.partNumber === String(inst.part_number || "") &&
        isNotSpatial(node.placementStatus);
      if (notDrawn) status = node.placementStatus;

      const rec = {
        ...inst,
        placement_status: status,
      };
      if (notDrawn && node.classificationDetail) {
        rec.classification_detail = node.classificationDetail;
      }

      this.instanceMap.set(name, rec);
      const isVis = !isNotSpatial(status);
      this.visibilityMap.set(name, isVis);

      if (status === STATUS_PLACED) placedCount++;
      else if (status === STATUS_IDENTITY) identityCount++;
      else if (status === STATUS_UNRESOLVED) unresolvedCount++;
      else if (status === STATUS_UNDECODABLE) undecodableCount++;
    }

    const counts = {
      total: instances.length,
      placed: placedCount,
      identity: identityCount,
      unresolved: unresolvedCount,
      undecodable: undecodableCount,
      flatPreview: this.isFlatPreview,
    };

    // 1. Render Summary Bar & Assembly Mass Rollup
    this.renderSummary(counts, { flatPreview: this.isFlatPreview });
    this.renderMassRollup();

    // 1b. Render Missing Parts Recovery Banner
    this.renderMissingPartsBanner(counts);

    // 2. Render Tree View
    const rootInfo = {
      name: productDoc.product_name || productDoc.title || "Assembly Root",
      detectedVersion: productDoc.detected_version || null,
      flatPreview: this.isFlatPreview,
    };
    const resolvedInstances = Array.from(this.instanceMap.values());
    this.renderTree(resolvedInstances, rootInfo, counts, { flatPreview: this.isFlatPreview });

    // 3. Setup Toolbar Controls (Exploded View slider) & Bulk Action Bar
    // Flat world-space mesh previews have baked identity transforms: clear and hide the
    // Explode toolbar rather than showing an empty or non-functional slider.
    // For non-flat assemblies where every instance shares origin identity placement,
    // also hide the toolbar since radial explode offsets produce no separation.
    if (this.isFlatPreview) {
      this.explodedScale = 0.0;
      if (this.toolbarContainer) {
        this.toolbarContainer.replaceChildren();
        this.toolbarContainer.hidden = true;
      }
      this.sliderInputEl = null;
      this.sliderValEl = null;
    } else {
      this.setupToolbar();
      if (this.toolbarContainer) {
        this.toolbarContainer.hidden = allInstancesShareOriginIdentity(resolvedInstances);
      }
    }
    this.setupActionBar();
    this._updateActionBarState();

    // 4. Clear or reset Inspector to idle state
    this.clearInspector();

    return this;
  }

  /**
   * Renders the summary bar with the 4-status tallies.
   *
   * @param {Object} counts
   * @param {Object} [options={}]
   */
  renderSummary(counts, options = {}) {
    if (!this.summaryContainer) return;
    const isFlat = Boolean((counts && counts.flatPreview) || options.flatPreview || this.isFlatPreview);
    const bar = createSummaryBarElement(counts, this.doc, {
      ...options,
      flatPreview: isFlat,
      activeStatuses: this.activeStatusFilters,
    });
    this._summaryChipButtons.clear();
    if (!isFlat && bar && bar.children) {
      for (const child of bar.children) {
        const filterStatus =
          typeof child.getAttribute === "function" ? child.getAttribute("data-status-filter") : null;
        if (!filterStatus) continue;
        this._summaryChipButtons.set(filterStatus, child);
        child.addEventListener("click", () => {
          if (filterStatus === "all") {
            this.clearStatusFilters();
          } else {
            this.toggleStatusFilter(filterStatus);
          }
        });
      }
    }
    this.summaryContainer.replaceChildren(bar);
  }

  /**
   * Synchronizes the hidden property and attribute on an element so both real
   * browsers and createMinimalDocument() stay consistent.
   *
   * @private
   * @param {any} el
   * @param {boolean} hidden
   */
  _setElHidden(el, hidden) {
    if (!el) return;
    const h = Boolean(hidden);
    el.hidden = h;
    if (h) {
      if (typeof el.setAttribute === "function") el.setAttribute("hidden", "");
    } else if (typeof el.removeAttribute === "function") {
      el.removeAttribute("hidden");
    }
  }

  /**
   * Binds listeners on the optional search input and inline clear button.
   *
   * @private
   */
  _bindSearchControls() {
    if (this.searchInput && typeof this.searchInput.addEventListener === "function") {
      this.searchInput.addEventListener("input", () => {
        this.setSearchQuery(this.searchInput.value || "");
      });
    }
    if (this.searchClearBtn && typeof this.searchClearBtn.addEventListener === "function") {
      this.searchClearBtn.addEventListener("click", () => {
        this.setSearchQuery("");
        if (this.searchInput && typeof this.searchInput.focus === "function") {
          this.searchInput.focus();
        }
      });
    }
    this._syncSearchClearVisibility();
  }

  /**
   * Updates the inline clear button visibility based on current search query text.
   *
   * @private
   */
  _syncSearchClearVisibility() {
    if (!this.searchClearBtn) return;
    const hasText = Boolean(this.searchQuery && this.searchQuery.length > 0);
    this._setElHidden(this.searchClearBtn, !hasText);
  }

  /**
   * Synchronizes aria-pressed and active classes on summary filter chips.
   *
   * @private
   */
  _syncSummaryChipStates() {
    const hasActive = this.activeStatusFilters.size > 0;
    for (const [key, btn] of this._summaryChipButtons.entries()) {
      if (!btn) continue;
      if (key === "all") {
        btn.classList.toggle("has-active-filters", hasActive);
      } else {
        const pressed = this.activeStatusFilters.has(key);
        btn.setAttribute("aria-pressed", String(pressed));
        btn.classList.toggle("is-active", pressed);
      }
    }
  }

  /**
   * Returns true if either text search or any status filter is currently active.
   *
   * @returns {boolean}
   */
  hasActiveFilters() {
    return Boolean((this.searchQuery || "").trim() || this.activeStatusFilters.size > 0);
  }

  /**
   * Sets the active text search query and reapplies tree filters.
   *
   * @param {string} query
   * @returns {{ shown: number, total: number }}
   */
  setSearchQuery(query) {
    const next = query == null ? "" : String(query);
    this.searchQuery = next;
    if (this.searchInput && this.searchInput.value !== next) {
      this.searchInput.value = next;
    }
    return this.applyFilters();
  }

  /**
   * Toggles a placement status filter chip on or off.
   * Flat preview mode is non-filterable.
   *
   * @param {string} status
   * @returns {boolean} Whether the status filter is now active
   */
  toggleStatusFilter(status) {
    if (this.isFlatPreview) return false;
    const valid =
      status === STATUS_PLACED ||
      status === STATUS_IDENTITY ||
      status === STATUS_UNRESOLVED ||
      status === STATUS_UNDECODABLE;
    if (!valid) return false;

    if (this.activeStatusFilters.has(status)) {
      this.activeStatusFilters.delete(status);
    } else {
      this.activeStatusFilters.add(status);
    }
    this._syncSummaryChipStates();
    this.applyFilters();
    return this.activeStatusFilters.has(status);
  }

  /**
   * Clears all active placement status filters while preserving text search.
   *
   * @returns {{ shown: number, total: number }}
   */
  clearStatusFilters() {
    if (this.activeStatusFilters.size > 0) {
      this.activeStatusFilters.clear();
      this._syncSummaryChipStates();
    }
    return this.applyFilters();
  }

  /**
   * Clears both text search and status filters.
   *
   * @param {{ focusSearch?: boolean }} [options={}]
   * @returns {{ shown: number, total: number }}
   */
  clearAllFilters(options = {}) {
    this.searchQuery = "";
    if (this.searchInput && this.searchInput.value !== "") {
      this.searchInput.value = "";
    }
    this.activeStatusFilters.clear();
    this._syncSummaryChipStates();
    const result = this.applyFilters();
    if (options.focusSearch && this.searchInput && typeof this.searchInput.focus === "function") {
      this.searchInput.focus();
    }
    return result;
  }

  /**
   * Applies unified text + status filtering (logical AND) to all rows in #assembly-tree,
   * updates #assembly-search-count, toggles the inline empty state, syncs roving tabindex,
   * and hides the hidden-selection banner if the selected row is now visible.
   *
   * @returns {{ shown: number, total: number }}
   */
  applyFilters() {
    const rawTrimmed = (this.searchQuery || "").trim();
    const q = rawTrimmed.toLowerCase();
    const hasStatus = this.activeStatusFilters.size > 0;
    const active = Boolean(q || hasStatus);

    let shown = 0;
    let total = 0;

    if (this._orderedRows.length > 0) {
      for (let i = 0; i < this._orderedRows.length; i++) {
        const row = this._orderedRows[i] && this._orderedRows[i].row;
        if (!row) continue;
        total += 1;
        const text = String(row.textContent || "").toLowerCase();
        const status = typeof row.getAttribute === "function" ? row.getAttribute("data-status") : "";
        const hit = (!q || text.includes(q)) && (!hasStatus || this.activeStatusFilters.has(status));
        this._setElHidden(row, !hit);
        if (hit) shown += 1;
      }
    } else if (this.treeListEl && this.treeListEl.children) {
      const children = this.treeListEl.children;
      for (let i = 0; i < children.length; i++) {
        const row = children[i];
        if (!this._isTreeNodeRow(row)) continue;
        total += 1;
        const text = String(row.textContent || "").toLowerCase();
        const status = typeof row.getAttribute === "function" ? row.getAttribute("data-status") : "";
        const hit = (!q || text.includes(q)) && (!hasStatus || this.activeStatusFilters.has(status));
        this._setElHidden(row, !hit);
        if (hit) shown += 1;
      }
    }

    if (this.searchCountEl) {
      this.searchCountEl.textContent = active
        ? `${shown} of ${total}`
        : total > 0
        ? `${total} part${total === 1 ? "" : "s"}`
        : "";
    }

    this._syncSearchClearVisibility();

    if (this._emptyStateEl) {
      const showEmpty = total > 0 && shown === 0 && active;
      this._setElHidden(this._emptyStateEl, !showEmpty);
      if (showEmpty) {
        if (this._emptySummaryEl) {
          if (q && hasStatus) {
            this._emptySummaryEl.textContent = `No parts match "${rawTrimmed}" with the selected status filters.`;
          } else if (q) {
            this._emptySummaryEl.textContent = `No parts match "${rawTrimmed}".`;
          } else {
            this._emptySummaryEl.textContent = "No parts match the selected status filters.";
          }
        }
        if (this._emptyClearBtnEl) {
          this._emptyClearBtnEl.textContent = q && !hasStatus ? "Clear search" : "Clear filters";
        }
      }
    }

    if (this.selectedInstanceId) {
      const selEntry = this.rowCache.get(this.selectedInstanceId);
      if (selEntry && selEntry.row && this._isRowVisible(selEntry.row)) {
        this._hideHiddenSelectionBanner();
      }
    }

    this.syncRovingTabindex();
    this._dispatchEvent("filter-changed", {
      query: this.searchQuery,
      statuses: Array.from(this.activeStatusFilters),
      shown,
      total,
    });
    return { shown, total };
  }

  /**
   * Lazily constructs the inline non-destructive hidden-selection banner DOM.
   * Zero innerHTML and zero querySelector calls.
   *
   * @private
   * @returns {{ msgEl: any, partNameEl: any, revealBtn: any, dismissBtn: any } | null}
   */
  _ensureHiddenSelectionBannerDom() {
    if (!this.hiddenSelectionBanner) return null;
    if (this._hiddenBannerDom) return this._hiddenBannerDom;

    const msgEl = this.doc.createElement("p");
    msgEl.className = "hidden-selection-msg";
    const prefixEl = this.doc.createElement("span");
    prefixEl.textContent = "Selected part ";
    const partNameEl = this.doc.createElement("strong");
    const suffixEl = this.doc.createElement("span");
    suffixEl.textContent = " is hidden by active filters.";
    msgEl.appendChild(prefixEl);
    msgEl.appendChild(partNameEl);
    msgEl.appendChild(suffixEl);

    const actionsEl = this.doc.createElement("div");
    actionsEl.className = "hidden-selection-actions";

    const revealBtn = this.doc.createElement("button");
    revealBtn.type = "button";
    revealBtn.className = "hidden-selection-reveal-btn";
    revealBtn.textContent = "Reveal in tree";
    revealBtn.addEventListener("click", () => {
      this.revealSelectedInTree();
    });

    const dismissBtn = this.doc.createElement("button");
    dismissBtn.type = "button";
    dismissBtn.className = "hidden-selection-dismiss-btn";
    dismissBtn.textContent = "Dismiss";
    dismissBtn.addEventListener("click", () => {
      this._hideHiddenSelectionBanner();
    });

    actionsEl.appendChild(revealBtn);
    actionsEl.appendChild(dismissBtn);
    this.hiddenSelectionBanner.replaceChildren(msgEl, actionsEl);

    this._hiddenBannerDom = { msgEl, partNameEl, revealBtn, dismissBtn };
    return this._hiddenBannerDom;
  }

  /**
   * Displays the inline banner informing the user that the selected part is hidden
   * by active filters, without clearing their active filters.
   *
   * @private
   * @param {Object} record
   */
  _showHiddenSelectionBanner(record) {
    const dom = this._ensureHiddenSelectionBannerDom();
    if (!dom || !this.hiddenSelectionBanner) return;
    dom.partNameEl.textContent = String((record && (record.instance_name || record.part_number)) || "");
    this._setElHidden(this.hiddenSelectionBanner, false);
  }

  /**
   * Hides the inline hidden-selection banner.
   *
   * @private
   */
  _hideHiddenSelectionBanner() {
    if (!this.hiddenSelectionBanner) return;
    this._setElHidden(this.hiddenSelectionBanner, true);
  }

  /**
   * Clears only the filters that hide the currently selected part, reapplies
   * filtering, hides the banner, and scrolls the selected row into view.
   *
   * @returns {boolean} True if a selected row was revealed
   */
  revealSelectedInTree() {
    if (!this.selectedInstanceId) {
      this._hideHiddenSelectionBanner();
      return false;
    }
    const entry = this.rowCache.get(this.selectedInstanceId);
    const row = entry && entry.row;
    if (!row) {
      this._hideHiddenSelectionBanner();
      return false;
    }

    const q = (this.searchQuery || "").trim().toLowerCase();
    if (q) {
      const text = String(row.textContent || "").toLowerCase();
      if (!text.includes(q)) {
        this.searchQuery = "";
        if (this.searchInput && this.searchInput.value !== "") {
          this.searchInput.value = "";
        }
      }
    }

    if (this.activeStatusFilters.size > 0) {
      const status = typeof row.getAttribute === "function" ? row.getAttribute("data-status") : "";
      if (!this.activeStatusFilters.has(status)) {
        this.activeStatusFilters.clear();
        this._syncSummaryChipStates();
      }
    }

    this.applyFilters();
    this._hideHiddenSelectionBanner();
    if (entry.selBtn) {
      this.syncRovingTabindex(entry.selBtn);
    }
    if (typeof row.scrollIntoView === "function") {
      row.scrollIntoView({ block: "nearest" });
    }
    return true;
  }

  /**
   * Computes the deduplicated list of missing part names using VirtualFileCatalog.listUnresolved
   * when available, falling back to unresolved records in instanceMap.
   *
   * @returns {string[]}
   */
  getMissingPartNames() {
    const records = Array.from(this.instanceMap.values());
    if (this.catalog && typeof this.catalog.listUnresolved === "function") {
      const missing = this.catalog.listUnresolved(records);
      if (missing.length > 0) return missing;
    }
    const seen = new Set();
    for (const rec of records) {
      if (rec.placement_status === STATUS_UNRESOLVED) {
        const key = rec.part_number || rec.instance_name;
        if (key) seen.add(key);
      }
    }
    return Array.from(seen);
  }

  /**
   * Renders or hides the inline Missing parts recovery banner below the summary bar.
   *
   * @param {Object} counts
   */
  renderMissingPartsBanner(counts = {}) {
    if (!this.missingBannerContainer) return;
    const unresolved = Number(counts.unresolved || 0);
    if (unresolved <= 0) {
      this.missingBannerContainer.replaceChildren();
      this.missingBannerContainer.hidden = true;
      return;
    }

    const missingNames = this.getMissingPartNames();
    const displayCount = missingNames.length > 0 ? missingNames : unresolved;
    const { messageEl, actionsEl, addBtn, folderBtn } = createMissingPartsBannerElement(
      displayCount,
      this.doc,
    );

    addBtn.addEventListener("click", () => {
      this.requestAddMissingFiles({ source: "banner" });
    });
    folderBtn.addEventListener("click", () => {
      this.requestSelectMissingFolder({ source: "banner" });
    });

    this.missingBannerContainer.replaceChildren(messageEl, actionsEl);
    this.missingBannerContainer.hidden = false;
  }

  /**
   * Triggers the file picker callback/event for adding missing .CATPart files.
   *
   * @param {Object} [context={}]
   */
  requestAddMissingFiles(context = {}) {
    if (typeof this.options.onAddMissingFiles === "function") {
      this.options.onAddMissingFiles(context);
    }
    this._dispatchEvent("add-missing-files", context);
  }

  /**
   * Triggers the folder picker callback/event for selecting a folder of missing parts.
   *
   * @param {Object} [context={}]
   */
  requestSelectMissingFolder(context = {}) {
    if (typeof this.options.onSelectMissingFolder === "function") {
      this.options.onSelectMissingFolder(context);
    }
    this._dispatchEvent("select-missing-folder", context);
  }

  /**
   * Returns true when the cached mass rollup strip is still mounted inside
   * `this.massRollupContainer`. Works with real DOM hosts, headless mock documents,
   * and minimal mock hosts exposing `children` without `contains()`.
   *
   * @private
   * @returns {boolean}
   */
  _isMassRollupMounted() {
    if (!this._massRollupDom || !this.massRollupContainer) return false;
    const { strip } = this._massRollupDom;
    const container = this.massRollupContainer;
    if (container.children && typeof container.children.length === "number") {
      for (let i = 0; i < container.children.length; i++) {
        if (container.children[i] === strip) return true;
      }
      return false;
    }
    return strip.parentNode === container;
  }

  /**
   * Computes and renders the assembly mass rollup strip across placed and
   * identity instances using GeometryPool's cached mass_properties.
   *
   * @returns {Object|null}
   */
  renderMassRollup() {
    if (this.isFlatPreview) {
      this.lastMassRollup = null;
      this._massRollupDom = null;
      if (this.massRollupContainer) {
        this.massRollupContainer.replaceChildren();
        this.massRollupContainer.hidden = true;
      }
      return null;
    }
    const instances = Array.from(this.instanceMap.values());
    const pool = this.scene && this.scene.geometryPool ? this.scene.geometryPool : null;
    const rollup = computeAssemblyMassRollup(instances, pool, this.massDensityGcm3);
    this.lastMassRollup = rollup;
    if (!this.massRollupContainer) return rollup;

    const renderOptions = {
      unit: this.massUnit,
      materialId: this.massMaterialId,
      densityGcm3: this.massDensityGcm3,
    };

    if (!this._isMassRollupMounted()) {
      let focusSelector = null;
      const active = this.doc && this.doc.activeElement ? this.doc.activeElement : null;
      if (active && isDescendantOf(active, this.massRollupContainer)) {
        const unitAttr = typeof active.getAttribute === "function" ? active.getAttribute("data-unit") : null;
        if (unitAttr && hasClassName(active, "unit-btn")) {
          focusSelector = `.unit-btn[data-unit="${unitAttr}"]`;
        } else if (hasClassName(active, "assembly-mass-select")) {
          focusSelector = "select.assembly-mass-select";
        }
      }

      this._massRollupDom = createAssemblyMassRollupDom(
        rollup,
        {
          ...renderOptions,
          onUnitChange: (nextUnit) => {
            this.massUnit = nextUnit;
            this.renderMassRollup();
            const selected = this.getSelectedInstance();
            if (selected) this.renderInspector(selected);
            if (this.onUnitChange) this.onUnitChange(nextUnit);
          },
          onMaterialChange: (nextMatId, nextDensity) => {
            this.massMaterialId = nextMatId;
            this.massDensityGcm3 = nextDensity;
            this.renderMassRollup();
            const selected = this.getSelectedInstance();
            if (selected) this.renderInspector(selected);
          },
        },
        this.doc,
      );
      this.massRollupContainer.replaceChildren(this._massRollupDom.strip);
      if (focusSelector && typeof this._massRollupDom.strip.querySelector === "function") {
        const restored = this._massRollupDom.strip.querySelector(focusSelector);
        if (restored && typeof restored.focus === "function") {
          restored.focus();
        }
      }
    } else {
      patchAssemblyMassRollupDom(this._massRollupDom, rollup, renderOptions);
    }

    this.massRollupContainer.hidden = false;
    return rollup;
  }

  /**
   * Synchronizes the assembly mass properties display unit from an external
   * unit selector without firing onUnitChange recursively.
   *
   * @param {string} nextUnit
   */
  setMassUnit(nextUnit) {
    const normalized = nextUnit || DEFAULT_UNIT;
    if (this.massUnit === normalized) return;
    this.massUnit = normalized;
    if (this.currentDocument) {
      this.renderMassRollup();
      const selected = this.getSelectedInstance();
      if (selected) this.renderInspector(selected);
    }
  }

  /**
   * Renders the hierarchical instance tree view.
   *
   * Guarantees:
   * - Unresolved parts are NEVER omitted from the tree.
   * - Root product row shows assembly filename and count breakdown.
   *
   * @param {Object[]} instances - Array of ProductInstanceRecord objects
   * @param {Object} [rootInfo={}]
   * @param {Object} [counts={}]
   * @param {Object} [options={}]
   */
  renderTree(instances, rootInfo = {}, counts = {}, options = {}) {
    if (!this.treeContainer) return;

    this.treeContainer.replaceChildren();
    this.rowCache.clear();
    this._orderedRows = [];

    // 1. Create root product container row, shared status descriptions, and expandable legend
    const rootEl = createRootRowElement(rootInfo, counts, this.doc, options);
    this.treeContainer.appendChild(rootEl);
    this.treeContainer.appendChild(createStatusDescriptionsElement(this.doc));
    this.treeContainer.appendChild(createStatusLegendElement(this.doc));

    // 2. Create instance <div> grid with delegated click, focusin, and keyboard listeners
    const grid = this.doc.createElement("div");
    grid.id = "assembly-tree";
    grid.className = "assembly-tree";
    grid.setAttribute("role", "grid");
    grid.setAttribute(
      "aria-labelledby",
      this.options.treeLabelledBy || this.options.listLabelledBy || "assembly-panel-heading"
    );
    this.treeListEl = grid;
    this._activeGridButton = null;

    const flatPreview = Boolean(rootInfo.flatPreview || counts.flatPreview || this.isFlatPreview);

    for (const inst of instances) {
      const name = inst.instance_name;
      const isVis = this.visibilityMap.get(name) !== false;
      const isIso = this.isolatedInstanceId === name;
      const isSel = this.selectedInstanceId === name;

      const { row: node, visBtn, isoBtn, selBtn, browseBtn, statusCell } = _createTreeNodeParts(inst, {
        visible: isVis,
        isolated: isIso,
        selected: isSel,
        flatPreview: Boolean(flatPreview || options.flatPreview),
      }, this.doc);

      const statusTarget = browseBtn || statusCell;
      const buttons = [visBtn, isoBtn, selBtn, statusTarget];
      const entry = {
        row: node,
        visBtn,
        isoBtn,
        selBtn,
        browseBtn,
        statusCell,
        buttons,
        index: this._orderedRows.length,
      };
      this.rowCache.set(name, entry);
      this._orderedRows.push(entry);
      grid.appendChild(node);
    }

    this._bindTreeListEvents(grid);
    this.treeContainer.appendChild(grid);

    // 3. Create inline empty-state panel for zero-match filter results
    const emptyEl = this.doc.createElement("div");
    emptyEl.className = "assembly-empty-state";
    emptyEl.setAttribute("role", "status");
    emptyEl.setAttribute("aria-live", "polite");
    this._setElHidden(emptyEl, true);

    const emptyTitle = this.doc.createElement("p");
    emptyTitle.className = "assembly-empty-title";
    emptyTitle.textContent = "No matching parts";

    const emptySummary = this.doc.createElement("p");
    emptySummary.className = "assembly-empty-summary";

    const emptyClearBtn = this.doc.createElement("button");
    emptyClearBtn.type = "button";
    emptyClearBtn.className = "assembly-empty-clear-btn";
    emptyClearBtn.textContent = "Clear filters";
    emptyClearBtn.addEventListener("click", () => {
      this.clearAllFilters({ focusSearch: true });
    });

    emptyEl.appendChild(emptyTitle);
    emptyEl.appendChild(emptySummary);
    emptyEl.appendChild(emptyClearBtn);
    this._emptyStateEl = emptyEl;
    this._emptySummaryEl = emptySummary;
    this._emptyClearBtnEl = emptyClearBtn;
    this.treeContainer.appendChild(emptyEl);

    this.applyFilters();
    this.syncRovingTabindex();
  }

  /**
   * Returns whether a grid row is currently visible (not hidden by filter).
   *
   * @private
   * @param {any} row
   * @returns {boolean}
   */
  _isRowVisible(row) {
    return !!(row && !row.hidden && !row.hasAttribute("hidden"));
  }

  /**
   * Returns the ordered focusable grid targets [vis, isolate, select, browse|statusCell] for a row.
   *
   * @private
   * @param {any} row
   * @returns {any[]}
   */
  _getRowButtons(row) {
    if (!row) return [];
    const id = typeof row.getAttribute === "function" ? row.getAttribute("data-instance-id") : null;
    if (id) {
      const cached = this.rowCache.get(id);
      if (cached && cached.row === row && Array.isArray(cached.buttons)) {
        return cached.buttons;
      }
    }
    if (typeof row.querySelector !== "function") return [];
    return [
      row.querySelector(".inst-vis-toggle"),
      row.querySelector(".inst-isolate-btn"),
      row.querySelector(".node-select-btn"),
      row.querySelector(".inst-browse-btn") || row.querySelector(".node-cell-status[tabindex]"),
    ].filter(Boolean);
  }

  /**
   * Resolves the cached rowCache entry (if any) and row element for a grid button.
   *
   * @private
   * @param {any} btn
   * @returns {{ row: any, entry: any }}
   */
  _resolveRowForButton(btn) {
    if (!btn) return { row: null, entry: null };
    const id = typeof btn.getAttribute === "function" ? btn.getAttribute("data-instance-id") : null;
    if (id) {
      const cached = this.rowCache.get(id);
      if (cached && Array.isArray(cached.buttons) && cached.buttons.includes(btn)) {
        return { row: cached.row, entry: cached };
      }
    }
    const row = typeof btn.closest === "function" ? btn.closest(".tree-node") : null;
    return { row, entry: null };
  }

  /**
   * Returns whether a child element of treeListEl is a `.tree-node` row.
   *
   * @private
   * @param {any} el
   * @returns {boolean}
   */
  _isTreeNodeRow(el) {
    return Boolean(el && el.classList && typeof el.classList.contains === "function" && el.classList.contains("tree-node"));
  }

  /**
   * Synchronizes the roving tabindex across #assembly-tree so that at most one
   * enabled button in a visible row holds tabindex="0" and all others hold "-1".
   *
   * Call after rendering or after filtering hides/shows rows.
   *
   * @param {any} [preferredBtn=null]
   * @returns {any|null} The active button holding tabindex="0", or null if none visible
   */
  syncRovingTabindex(preferredBtn = null) {
    if (!this.treeListEl) {
      this._activeGridButton = null;
      return null;
    }

    const isEligible = (btn) => {
      if (!btn || btn.disabled) return false;
      const { row } = this._resolveRowForButton(btn);
      return !!(row && row.parentNode === this.treeListEl && this._isRowVisible(row));
    };

    let activeBtn = null;
    if (isEligible(preferredBtn)) {
      activeBtn = preferredBtn;
    } else if (isEligible(this._activeGridButton)) {
      activeBtn = this._activeGridButton;
    } else {
      for (let i = 0; i < this._orderedRows.length; i++) {
        const entry = this._orderedRows[i];
        const row = entry && entry.row;
        if (!row || row.parentNode !== this.treeListEl || !this._isRowVisible(row)) continue;
        const firstEnabled = entry.buttons.find((b) => !b.disabled);
        if (firstEnabled) {
          activeBtn = firstEnabled;
          break;
        }
      }
      if (!activeBtn && this.treeListEl.children) {
        const children = this.treeListEl.children;
        for (let i = 0; i < children.length; i++) {
          const row = children[i];
          if (!this._isRowVisible(row) || !this._isTreeNodeRow(row)) continue;
          const firstEnabled = this._getRowButtons(row).find((b) => !b.disabled);
          if (firstEnabled) {
            activeBtn = firstEnabled;
            break;
          }
        }
      }
    }

    const prevBtn = this._activeGridButton;
    if (activeBtn && activeBtn === prevBtn && activeBtn.getAttribute("tabindex") === "0") {
      return activeBtn;
    }
    if (prevBtn && prevBtn !== activeBtn && prevBtn.getAttribute("tabindex") !== "-1") {
      prevBtn.setAttribute("tabindex", "-1");
    }
    if (activeBtn && activeBtn.getAttribute("tabindex") !== "0") {
      activeBtn.setAttribute("tabindex", "0");
    }
    this._activeGridButton = activeBtn;
    return activeBtn;
  }

  /**
   * Handles WAI-ARIA grid keyboard navigation (Arrow keys, Home, End) on #assembly-tree.
   *
   * @private
   * @param {KeyboardEvent} ev
   */
  _handleTreeKeydown(ev) {
    if (!ev || !this.treeListEl) return;
    const key = ev.key;
    if (
      key !== "ArrowUp" &&
      key !== "ArrowDown" &&
      key !== "ArrowLeft" &&
      key !== "ArrowRight" &&
      key !== "Home" &&
      key !== "End"
    ) {
      return;
    }

    const currentBtn = ev.target && typeof ev.target.closest === "function"
      ? ev.target.closest("button, .node-cell-status[tabindex]")
      : null;
    if (!currentBtn) return;

    const { row: currentRow, entry: cachedEntry } = this._resolveRowForButton(currentBtn);
    if (!currentRow || currentRow.parentNode !== this.treeListEl || !this._isRowVisible(currentRow)) {
      return;
    }

    const rowButtons = cachedEntry ? cachedEntry.buttons : this._getRowButtons(currentRow);
    const colIdx = rowButtons.indexOf(currentBtn);
    if (colIdx === -1) return;

    const pickInButtons = (btns, preferredCol) => {
      if (btns[preferredCol] && !btns[preferredCol].disabled) return btns[preferredCol];
      return btns.find((b) => !b.disabled) || null;
    };

    const pickLastEnabled = (btns) => {
      for (let c = btns.length - 1; c >= 0; c--) {
        if (!btns[c].disabled) return btns[c];
      }
      return null;
    };

    let targetBtn = null;

    if (key === "ArrowRight") {
      for (let c = colIdx + 1; c < rowButtons.length; c++) {
        if (!rowButtons[c].disabled) {
          targetBtn = rowButtons[c];
          break;
        }
      }
    } else if (key === "ArrowLeft") {
      for (let c = colIdx - 1; c >= 0; c--) {
        if (!rowButtons[c].disabled) {
          targetBtn = rowButtons[c];
          break;
        }
      }
    } else if (key === "Home" && !ev.ctrlKey) {
      targetBtn = rowButtons.find((b) => !b.disabled) || null;
    } else if (key === "End" && !ev.ctrlKey) {
      targetBtn = pickLastEnabled(rowButtons);
    } else {
      const hasOrderedEntry = Boolean(
        cachedEntry &&
        cachedEntry.row === currentRow &&
        this._orderedRows[cachedEntry.index] === cachedEntry
      );

      if (hasOrderedEntry) {
        const ordered = this._orderedRows;
        if (key === "ArrowDown") {
          for (let i = cachedEntry.index + 1; i < ordered.length; i++) {
            const entry = ordered[i];
            if (entry.row && entry.row.parentNode === this.treeListEl && this._isRowVisible(entry.row)) {
              targetBtn = pickInButtons(entry.buttons, colIdx);
              break;
            }
          }
        } else if (key === "ArrowUp") {
          for (let i = cachedEntry.index - 1; i >= 0; i--) {
            const entry = ordered[i];
            if (entry.row && entry.row.parentNode === this.treeListEl && this._isRowVisible(entry.row)) {
              targetBtn = pickInButtons(entry.buttons, colIdx);
              break;
            }
          }
        } else if (key === "Home") {
          for (let i = 0; i < ordered.length; i++) {
            const entry = ordered[i];
            if (entry.row && entry.row.parentNode === this.treeListEl && this._isRowVisible(entry.row)) {
              targetBtn = entry.buttons.find((b) => !b.disabled) || null;
              break;
            }
          }
        } else if (key === "End") {
          for (let i = ordered.length - 1; i >= 0; i--) {
            const entry = ordered[i];
            if (entry.row && entry.row.parentNode === this.treeListEl && this._isRowVisible(entry.row)) {
              targetBtn = pickLastEnabled(entry.buttons);
              break;
            }
          }
        }
      } else {
        // Fallback for uncached .tree-node rows inserted directly into treeListEl
        const children = this.treeListEl.children || [];
        const visibleRows = [];
        for (let i = 0; i < children.length; i++) {
          const row = children[i];
          if (this._isRowVisible(row) && this._isTreeNodeRow(row)) {
            visibleRows.push(row);
          }
        }
        const rowIdx = visibleRows.indexOf(currentRow);
        if (rowIdx !== -1) {
          if (key === "ArrowDown" && rowIdx + 1 < visibleRows.length) {
            targetBtn = pickInButtons(this._getRowButtons(visibleRows[rowIdx + 1]), colIdx);
          } else if (key === "ArrowUp" && rowIdx - 1 >= 0) {
            targetBtn = pickInButtons(this._getRowButtons(visibleRows[rowIdx - 1]), colIdx);
          } else if (key === "Home" && visibleRows.length > 0) {
            targetBtn = this._getRowButtons(visibleRows[0]).find((b) => !b.disabled) || null;
          } else if (key === "End" && visibleRows.length > 0) {
            targetBtn = pickLastEnabled(this._getRowButtons(visibleRows[visibleRows.length - 1]));
          }
        }
      }
    }

    if (typeof ev.preventDefault === "function") ev.preventDefault();
    if (targetBtn) {
      this.syncRovingTabindex(targetBtn);
      if (typeof targetBtn.focus === "function") targetBtn.focus();
    }
  }

  /**
   * Binds delegated click and keyboard listeners on the instance <div> grid element.
   *
   * @private
   * @param {any} grid
   */
  _bindTreeListEvents(grid) {
    const findClosestFromTarget = (rawTarget, sel) => {
      if (!rawTarget) return null;
      const target = rawTarget.nodeType === 1 ? rawTarget : rawTarget.parentElement || rawTarget.parentNode;
      if (!target || typeof target.closest !== "function") return null;
      return target.closest(sel);
    };

    grid.addEventListener("click", (ev) => {
      const rawTarget = ev && ev.target;
      if (!rawTarget) return;

      const visBtn = findClosestFromTarget(rawTarget, ".inst-vis-toggle");
      if (visBtn && visBtn !== grid) {
        if (visBtn.disabled) return;
        this.syncRovingTabindex(visBtn);
        const id = visBtn.getAttribute("data-instance-id");
        if (id) this.toggleInstanceVisibility(id);
        return;
      }

      const isoBtn = findClosestFromTarget(rawTarget, ".inst-isolate-btn");
      if (isoBtn && isoBtn !== grid) {
        if (isoBtn.disabled) return;
        this.syncRovingTabindex(isoBtn);
        const id = isoBtn.getAttribute("data-instance-id");
        if (id) this.isolateInstance(id);
        return;
      }

      const browseBtn = findClosestFromTarget(rawTarget, ".inst-browse-btn");
      if (browseBtn && browseBtn !== grid) {
        if (!browseBtn.disabled) this.syncRovingTabindex(browseBtn);
        const id = browseBtn.getAttribute("data-instance-id") || "";
        const partNumber = browseBtn.getAttribute("data-part-number") || "";
        this.requestAddMissingFiles({ source: "tree-row", instanceId: id, partNumber });
        return;
      }

      const row = findClosestFromTarget(rawTarget, ".tree-node");
      if (row && row !== grid) {
        const id = row.getAttribute("data-instance-id");
        const cached = id ? this.rowCache.get(id) : null;
        const selBtn = (cached && cached.selBtn) || (typeof row.querySelector === "function" ? row.querySelector(".node-select-btn") : null);
        if (selBtn && !selBtn.disabled) this.syncRovingTabindex(selBtn);
        if (id) this.selectInstance(id);
      }
    });

    grid.addEventListener("keydown", (ev) => this._handleTreeKeydown(ev));
    grid.addEventListener("focusin", (ev) => {
      const btn = findClosestFromTarget(ev && ev.target, "button, .node-cell-status[tabindex]");
      if (btn && btn !== grid && !btn.disabled) {
        if (btn === this._activeGridButton && btn.getAttribute("tabindex") === "0") {
          return;
        }
        this.syncRovingTabindex(btn);
      }
    });
  }

  /**
   * Updates a cached visibility toggle button via class and attributes (no innerHTML).
   *
   * @private
   * @param {any} visBtn
   * @param {boolean} isVis
   */
  _updateVisibilityButton(visBtn, isVis) {
    if (!visBtn) return;
    visBtn.classList.toggle("is-hidden", !isVis);
    visBtn.setAttribute("aria-pressed", String(isVis));
    visBtn.title = isVis ? "Hide instance" : "Show instance";
  }

  /**
   * Selects an instance in the tree and updates the Inspector.
   *
   * Dispatches 'instance-selected' event and invokes onSelectInstance callback.
   *
   * @param {string} instanceId
   * @returns {Object|null} The selected instance record
   */
  selectInstance(instanceId, opts = {}) {
    const record = this.instanceMap.get(instanceId);
    if (!record) return null;

    const prevSelectedId = this.selectedInstanceId;
    this.selectedInstanceId = instanceId;

    // Update tree node visual and ARIA selection state in O(1) via rowCache
    if (prevSelectedId && prevSelectedId !== instanceId) {
      const prevEntry = this.rowCache.get(prevSelectedId);
      if (prevEntry && prevEntry.row) {
        prevEntry.row.classList.remove("selected");
        prevEntry.row.setAttribute("aria-selected", "false");
      }
      if (prevEntry && prevEntry.selBtn) {
        prevEntry.selBtn.removeAttribute("aria-current");
      }
    }
    const nextEntry = this.rowCache.get(instanceId);
    if (nextEntry && nextEntry.row) {
      nextEntry.row.classList.add("selected");
      nextEntry.row.setAttribute("aria-selected", "true");
    }
    if (nextEntry && nextEntry.selBtn) {
      nextEntry.selBtn.setAttribute("aria-current", "true");
    }

    // Apply non-mutating 3D selection highlight
    if (this.scene && typeof this.scene.setSelectedInstance === "function") {
      this.scene.setSelectedInstance(instanceId);
    }

    // Update Inspector panel
    this.renderInspector(record);

    // Signal active filters non-destructively when the selected row is hidden
    if (nextEntry && nextEntry.row && !this._isRowVisible(nextEntry.row)) {
      this._showHiddenSelectionBanner(record);
    } else {
      this._hideHiddenSelectionBanner();
    }

    // Keep Ghost Others synchronized with the active selection
    if (this.ghostOthersActive) {
      if (this._isSelectionSpatial()) {
        if (this.scene && typeof this.scene.ghostOthers === "function") {
          this.scene.ghostOthers(instanceId, true);
        }
      } else {
        this.clearGhostOthers();
      }
    }
    this._updateActionBarState();

    // Callback notification
    if (typeof this.options.onSelectInstance === "function") {
      this.options.onSelectInstance(record, this.getSelectedNodeElement(), opts);
    }

    // Dispatch DOM event
    this._dispatchEvent("instance-selected", {
      instanceId,
      instance: record,
      transform: record.transform || null,
      placementStatus: record.placement_status,
      pairingRule: record.pairing_rule || null,
    });

    return record;
  }

  /**
   * Clears the active instance selection, tree row highlight, inspector,
   * ghosting, and 3D selection material.
   *
   * @returns {null}
   */
  clearSelection() {
    const prevSelectedId = this.selectedInstanceId;
    this.selectedInstanceId = null;

    if (prevSelectedId) {
      const prevEntry = this.rowCache.get(prevSelectedId);
      if (prevEntry && prevEntry.row) {
        prevEntry.row.classList.remove("selected");
        prevEntry.row.setAttribute("aria-selected", "false");
      }
      if (prevEntry && prevEntry.selBtn) {
        prevEntry.selBtn.removeAttribute("aria-current");
      }
    }

    if (this.scene && typeof this.scene.clearSelection === "function") {
      this.scene.clearSelection();
    }

    if (this.ghostOthersActive) {
      this.clearGhostOthers();
    }

    this.renderInspector(null);
    this._updateActionBarState();

    if (typeof this.options.onSelectInstance === "function") {
      this.options.onSelectInstance(null, null, { frame: false });
    }

    this._dispatchEvent("instance-selected", {
      instanceId: null,
      instance: null,
      transform: null,
      placementStatus: null,
      pairingRule: null,
    });

    return null;
  }

  /**
   * Retrieves the currently selected tree node DOM element.
   *
   * @returns {any}
   */
  getSelectedNodeElement() {
    if (!this.selectedInstanceId) return null;
    const entry = this.rowCache.get(this.selectedInstanceId);
    return entry ? entry.row : null;
  }

  /**
   * Retrieves the currently selected instance record.
   *
   * @returns {Object|null}
   */
  getSelectedInstance() {
    return this.selectedInstanceId ? this.instanceMap.get(this.selectedInstanceId) || null : null;
  }

  /**
   * Renders the Inspector sidebar with instance details and transform table.
   *
   * @param {Object} record
   */
  renderInspector(record) {
    if (!this.inspectorContainer) return;
    if (!record) {
      this.inspectorContainer.replaceChildren(createInspectorElement(null, {}, this.doc));
      return;
    }

    const pn = record.part_number;
    const pool = this.scene && this.scene.geometryPool ? this.scene.geometryPool : null;
    const poolEntry =
      pn && pool && typeof pool.get === "function" ? pool.get(pn) : null;
    const massProperties = poolEntry
      ? poolEntry.massProperties || (poolEntry.summary && poolEntry.summary.mass_properties) || null
      : null;
    const baseOpts = {
      flatPreview: Boolean(this.isFlatPreview),
      previewNote: this.isFlatPreview
        ? (this.currentDocument && this.currentDocument.preview_note) || DEFAULT_FLAT_PREVIEW_NOTE
        : undefined,
      summary: poolEntry ? poolEntry.summary || null : null,
      massProperties,
      unit: this.massUnit,
      densityGcm3: this.massDensityGcm3,
    };

    const normStatus = normalizeStatus(record.placement_status);
    const canShowProperties =
      this.isFlatPreview || normStatus === STATUS_PLACED || normStatus === STATUS_IDENTITY;

    if (massProperties || !canShowProperties) {
      this.inspectorContainer.replaceChildren(createInspectorElement(record, baseOpts, this.doc));
      return;
    }

    const cachedMetrics =
      pn && this.scene && typeof this.scene.getPartMetrics === "function"
        ? this.scene.getPartMetrics(pn)
        : null;

    if (cachedMetrics) {
      this.inspectorContainer.replaceChildren(
        createInspectorElement(record, { ...baseOpts, metrics: cachedMetrics }, this.doc),
      );
      return;
    }

    const hasGeometry =
      !!(
        pn &&
        pool &&
        typeof pool.has === "function" &&
        pool.has(pn) &&
        typeof this.scene.ensurePartMetrics === "function"
      );

    this.inspectorContainer.replaceChildren(
      createInspectorElement(record, { ...baseOpts, metricsLoading: hasGeometry }, this.doc),
    );

    if (hasGeometry) {
      const targetId = record.instance_name;
      this.scene
        .ensurePartMetrics(pn)
        .then((metrics) => {
          if (
            !metrics ||
            !this.inspectorContainer ||
            this.selectedInstanceId !== targetId ||
            this.instanceMap.get(targetId) !== record
          ) {
            return;
          }
          this.inspectorContainer.replaceChildren(
            createInspectorElement(record, { ...baseOpts, metrics }, this.doc),
          );
        })
        .catch(() => {});
    }
  }

  /**
   * Clears the Inspector panel to the default placeholder.
   */
  clearInspector() {
    if (!this.inspectorContainer) return;
    this.inspectorContainer.replaceChildren(createInspectorElement(null, {}, this.doc));
  }

  /**
   * Sets visibility for a specific instance.
   *
   * @param {string} instanceId
   * @param {boolean} visible
   * @returns {boolean} Whether visibility changed
   */
  setInstanceVisibility(instanceId, visible) {
    const record = this.instanceMap.get(instanceId);
    if (!record) return false;

    // Unresolved and undecodable parts cannot be made visible in 3D scene
    if (isNotSpatial(record.placement_status)) {
      this.visibilityMap.set(instanceId, false);
      return false;
    }

    const isVis = !!visible;
    const prevVis = this.visibilityMap.get(instanceId);
    this.visibilityMap.set(instanceId, isVis);

    // Update 3D scene
    if (this.scene && typeof this.scene.setInstanceVisibility === "function") {
      this.scene.setInstanceVisibility(instanceId, isVis);
    }

    // Update tree node button UI in O(1) via rowCache when state changed (zero querySelector / innerHTML)
    if (prevVis !== isVis) {
      const cached = this.rowCache.get(instanceId);
      if (cached && cached.visBtn) {
        this._updateVisibilityButton(cached.visBtn, isVis);
      }
    }

    // Callback notification
    if (typeof this.options.onToggleVisibility === "function") {
      this.options.onToggleVisibility(instanceId, isVis);
    }

    this._dispatchEvent("instance-visibility-changed", {
      instanceId,
      visible: isVis,
    });

    return isVis;
  }

  /**
   * Toggles visibility for a specific instance.
   *
   * @param {string} instanceId
   * @returns {boolean} New visibility state
   */
  toggleInstanceVisibility(instanceId) {
    const curr = this.visibilityMap.get(instanceId) !== false;
    return this.setInstanceVisibility(instanceId, !curr);
  }

  /**
   * Gets current visibility state of an instance.
   *
   * @param {string} instanceId
   * @returns {boolean}
   */
  getInstanceVisibility(instanceId) {
    return this.visibilityMap.get(instanceId) !== false;
  }

  /**
   * Isolates an instance (hides all others). If already isolated, restores all.
   *
   * @param {string|null} instanceId
   * @returns {string|null} Currently isolated instance ID (or null if restored)
   */
  isolateInstance(instanceId) {
    const prevIsolatedId = this.isolatedInstanceId;
    const wanted = instanceId ? this.instanceMap.get(instanceId) : null;
    if (wanted && isNotSpatial(wanted.placement_status)) return prevIsolatedId;
    const restoring = !instanceId || prevIsolatedId === instanceId;
    this.isolatedInstanceId = restoring ? null : instanceId;

    const hasSceneIsolate = !!(this.scene && typeof this.scene.isolateInstance === "function");
    const hasSceneSetVis = !!(this.scene && typeof this.scene.setInstanceVisibility === "function");

    // Single linear UI pass: update visibilityMap and changed cached visibility buttons without calling scene.setInstanceVisibility when scene.isolateInstance exists
    for (const [id, rec] of this.instanceMap) {
      if (isNotSpatial(rec.placement_status)) {
        this.visibilityMap.set(id, false);
        continue;
      }
      const isVis = restoring ? true : id === instanceId;
      const prevVis = this.visibilityMap.get(id);
      this.visibilityMap.set(id, isVis);
      if (prevVis !== isVis) {
        const entry = this.rowCache.get(id);
        if (entry && entry.visBtn) {
          this._updateVisibilityButton(entry.visBtn, isVis);
        }
      }
      if (!hasSceneIsolate && hasSceneSetVis) {
        this.scene.setInstanceVisibility(id, isVis);
      }
    }

    // Update isolate button UI in O(1) on previous and next isolated rows only
    if (prevIsolatedId && prevIsolatedId !== this.isolatedInstanceId) {
      const prevEntry = this.rowCache.get(prevIsolatedId);
      if (prevEntry && prevEntry.isoBtn) {
        prevEntry.isoBtn.classList.remove("is-isolated");
        prevEntry.isoBtn.setAttribute("aria-pressed", "false");
        prevEntry.isoBtn.title = "Isolate instance";
      }
    }
    if (this.isolatedInstanceId) {
      const nextEntry = this.rowCache.get(this.isolatedInstanceId);
      if (nextEntry && nextEntry.isoBtn) {
        nextEntry.isoBtn.classList.add("is-isolated");
        nextEntry.isoBtn.setAttribute("aria-pressed", "true");
        nextEntry.isoBtn.title = "Restore all instances";
      }
    }

    // Delegate once to scene isolateInstance if available
    if (hasSceneIsolate) {
      this.scene.isolateInstance(this.isolatedInstanceId);
    }

    // Callback notification
    if (typeof this.options.onIsolateInstance === "function") {
      this.options.onIsolateInstance(instanceId, this.isolatedInstanceId !== null);
    }

    this._dispatchEvent("instance-isolated", {
      instanceId,
      isIsolated: this.isolatedInstanceId !== null,
    });

    return this.isolatedInstanceId;
  }

  /**
   * Retrieves the currently isolated instance ID.
   *
   * @returns {string|null}
   */
  getIsolatedInstance() {
    return this.isolatedInstanceId;
  }

  // --- Bulk Action Bar & BOM Export ------------------------------------------

  /**
   * Returns whether the currently selected instance is placed or identity
   * (eligible for Hide Others and Ghost Others).
   *
   * @private
   * @returns {boolean}
   */
  _isSelectionSpatial() {
    const rec = this.getSelectedInstance();
    if (!rec) return false;
    const status = normalizeStatus(rec.placement_status);
    return status === STATUS_PLACED || status === STATUS_IDENTITY;
  }

  /**
   * Sets up or binds the compact two-row bulk action bar inside actionsContainer.
   * If the container already contains static buttons (e.g. localized viewer HTML),
   * binds to them in place; otherwise builds the DOM elements dynamically.
   */
  setupActionBar() {
    if (!this.actionsContainer) return;

    let showAllBtn = this.actionsContainer.querySelector("#assembly-show-all");
    let hideOthersBtn = this.actionsContainer.querySelector("#assembly-hide-others");
    let ghostOthersBtn = this.actionsContainer.querySelector("#assembly-ghost-others");
    let exportCsvBtn = this.actionsContainer.querySelector("#assembly-export-csv");
    let exportJsonBtn = this.actionsContainer.querySelector("#assembly-export-json");

    if (!showAllBtn || !hideOthersBtn || !ghostOthersBtn || !exportCsvBtn || !exportJsonBtn) {
      const rowVis = this.doc.createElement("div");
      rowVis.className = "assembly-actions-row assembly-actions-vis";

      showAllBtn = this.doc.createElement("button");
      showAllBtn.type = "button";
      showAllBtn.id = "assembly-show-all";
      showAllBtn.className = "assembly-action-btn";
      showAllBtn.textContent = "Show All";
      rowVis.appendChild(showAllBtn);

      hideOthersBtn = this.doc.createElement("button");
      hideOthersBtn.type = "button";
      hideOthersBtn.id = "assembly-hide-others";
      hideOthersBtn.className = "assembly-action-btn";
      hideOthersBtn.textContent = "Hide Others";
      hideOthersBtn.disabled = true;
      rowVis.appendChild(hideOthersBtn);

      ghostOthersBtn = this.doc.createElement("button");
      ghostOthersBtn.type = "button";
      ghostOthersBtn.id = "assembly-ghost-others";
      ghostOthersBtn.className = "assembly-action-btn";
      ghostOthersBtn.setAttribute("aria-pressed", "false");
      ghostOthersBtn.textContent = "Ghost Others";
      ghostOthersBtn.disabled = true;
      rowVis.appendChild(ghostOthersBtn);

      const rowExport = this.doc.createElement("div");
      rowExport.className = "assembly-actions-row assembly-actions-export";

      exportCsvBtn = this.doc.createElement("button");
      exportCsvBtn.type = "button";
      exportCsvBtn.id = "assembly-export-csv";
      exportCsvBtn.className = "assembly-action-btn assembly-action-export";
      exportCsvBtn.innerHTML = `${SVG_ICONS.download}<span>Export CSV</span>`;
      rowExport.appendChild(exportCsvBtn);

      exportJsonBtn = this.doc.createElement("button");
      exportJsonBtn.type = "button";
      exportJsonBtn.id = "assembly-export-json";
      exportJsonBtn.className = "assembly-action-btn assembly-action-export";
      exportJsonBtn.innerHTML = `${SVG_ICONS.download}<span>Export JSON</span>`;
      rowExport.appendChild(exportJsonBtn);

      this.actionsContainer.replaceChildren(rowVis, rowExport);
      this._actionsBound = false;
    }

    this.showAllBtnEl = showAllBtn;
    this.hideOthersBtnEl = hideOthersBtn;
    this.ghostOthersBtnEl = ghostOthersBtn;
    this.exportCsvBtnEl = exportCsvBtn;
    this.exportJsonBtnEl = exportJsonBtn;

    if (!this._actionsBound) {
      this._actionsBound = true;
      this.showAllBtnEl.addEventListener("click", () => this.showAll());
      this.hideOthersBtnEl.addEventListener("click", () => this.hideOthers());
      this.ghostOthersBtnEl.addEventListener("click", () => this.toggleGhostOthers());
      this.exportCsvBtnEl.addEventListener("click", () => this.exportBomCsv());
      this.exportJsonBtnEl.addEventListener("click", () => this.exportBomJson());
    }

    this._updateActionBarState();
  }

  /**
   * Synchronizes enabled/disabled and aria-pressed states of the bulk action bar.
   *
   * @private
   */
  _updateActionBarState() {
    const hasInstances = this.instanceMap.size > 0;
    const canActOnSelection = this._isSelectionSpatial();

    if (this.showAllBtnEl) {
      this.showAllBtnEl.disabled = !hasInstances;
    }
    if (this.hideOthersBtnEl) {
      this.hideOthersBtnEl.disabled = !canActOnSelection;
    }
    if (this.ghostOthersBtnEl) {
      this.ghostOthersBtnEl.disabled = !canActOnSelection;
      const pressed = this.ghostOthersActive && canActOnSelection;
      this.ghostOthersBtnEl.setAttribute("aria-pressed", pressed ? "true" : "false");
      if (pressed) {
        this.ghostOthersBtnEl.classList.add("is-active");
      } else {
        this.ghostOthersBtnEl.classList.remove("is-active");
      }
    }
    if (this.exportCsvBtnEl) {
      this.exportCsvBtnEl.disabled = !hasInstances;
    }
    if (this.exportJsonBtnEl) {
      this.exportJsonBtnEl.disabled = !hasInstances;
    }
  }

  /**
   * Restores visibility for all placed and identity instances, clears active
   * isolation state, updates every tree row eye/isolate icon, and delegates to
   * AssemblyScene.setAllVisibility(true) + AssemblyScene.clearIsolation() while
   * keeping unresolved parts hidden.
   */
  showAll() {
    this.isolatedInstanceId = null;

    for (const [id, rec] of this.instanceMap) {
      const isVis = !isNotSpatial(rec.placement_status);
      this.visibilityMap.set(id, isVis);

      const cached = this.rowCache.get(id);
      if (cached && isVis) {
        if (cached.visBtn) this._updateVisibilityButton(cached.visBtn, true);
        if (cached.isoBtn) {
          cached.isoBtn.classList.remove("is-isolated");
          cached.isoBtn.setAttribute("aria-pressed", "false");
          cached.isoBtn.title = "Isolate instance";
        }
      }
    }

    if (this.scene) {
      if (typeof this.scene.setAllVisibility === "function") {
        this.scene.setAllVisibility(true);
      }
      if (typeof this.scene.clearIsolation === "function") {
        this.scene.clearIsolation();
      }
    }

    this._updateActionBarState();

    if (typeof this.options.onShowAll === "function") {
      this.options.onShowAll();
    }

    this._dispatchEvent("assembly-show-all", {
      totalInstances: this.instanceMap.size,
    });
  }

  /**
   * Isolates the currently selected placed or identity instance, hiding all
   * other instances and synchronizing every tree row eye and isolate button.
   *
   * @returns {string|null} Isolated instance ID, or null if selection is not spatial
   */
  hideOthers() {
    if (!this._isSelectionSpatial()) return null;
    const targetId = this.selectedInstanceId;
    this.isolatedInstanceId = targetId;

    for (const [id] of this.instanceMap) {
      this.setInstanceVisibility(id, id === targetId);
    }

    if (this.scene && typeof this.scene.isolateInstance === "function") {
      this.scene.isolateInstance(targetId, true);
    }

    if (this.treeListEl) {
      const allBtns = this.treeListEl.querySelectorAll(".inst-isolate-btn");
      for (const btn of allBtns) {
        const id = btn.getAttribute("data-instance-id");
        const rec = this.instanceMap.get(id);
        if (rec && isNotSpatial(rec.placement_status)) continue;
        if (id === targetId) {
          btn.classList.add("is-isolated");
          btn.setAttribute("aria-pressed", "true");
          btn.title = "Restore all instances";
        } else {
          btn.classList.remove("is-isolated");
          btn.setAttribute("aria-pressed", "false");
          btn.title = "Isolate instance";
        }
      }
    }

    this._updateActionBarState();

    if (typeof this.options.onIsolateInstance === "function") {
      this.options.onIsolateInstance(targetId, true);
    }

    this._dispatchEvent("instance-isolated", {
      instanceId: targetId,
      isIsolated: true,
    });

    return targetId;
  }

  /**
   * Toggles translucent ghosting on all non-selected placed/identity instances
   * while keeping the selected instance solid.
   *
   * @param {boolean} [force]
   * @returns {boolean} Whether ghosting is now active
   */
  toggleGhostOthers(force) {
    if (!this._isSelectionSpatial()) {
      this.clearGhostOthers();
      return false;
    }

    const nextActive = typeof force === "boolean" ? force : !this.ghostOthersActive;
    if (!nextActive) {
      this.clearGhostOthers();
      return false;
    }

    this.ghostOthersActive = true;
    const targetId = this.selectedInstanceId;
    if (this.scene && typeof this.scene.ghostOthers === "function") {
      this.scene.ghostOthers(targetId, true);
    }

    this._updateActionBarState();

    if (typeof this.options.onGhostChange === "function") {
      this.options.onGhostChange(targetId, true);
    }

    this._dispatchEvent("assembly-ghost-changed", {
      instanceId: targetId,
      active: true,
    });

    return true;
  }

  /**
   * Clears active ghosting and restores original solid materials.
   */
  clearGhostOthers() {
    const wasActive = this.ghostOthersActive;
    this.ghostOthersActive = false;
    if (this.scene && typeof this.scene.clearGhosting === "function") {
      this.scene.clearGhosting();
    }
    this._updateActionBarState();

    if (wasActive) {
      if (typeof this.options.onGhostChange === "function") {
        this.options.onGhostChange(null, false);
      }
      this._dispatchEvent("assembly-ghost-changed", {
        instanceId: null,
        active: false,
      });
    }
  }

  /**
   * Triggers a local browser download for generated text content.
   *
   * @private
   * @param {string} filename
   * @param {string} mimeType
   * @param {string} content
   * @returns {{ filename: string, mimeType: string, content: string }}
   */
  _triggerDownload(filename, mimeType, content) {
    const payload = { filename, mimeType, content };

    if (typeof this.options.onExportBom === "function") {
      this.options.onExportBom(payload);
    }

    if (
      typeof Blob !== "undefined" &&
      typeof URL !== "undefined" &&
      typeof URL.createObjectURL === "function" &&
      this.doc &&
      this.doc.body &&
      typeof this.doc.createElement === "function"
    ) {
      const blob = new Blob([content], { type: mimeType });
      const url = URL.createObjectURL(blob);
      const a = this.doc.createElement("a");
      a.href = url;
      a.download = filename;
      this.doc.body.appendChild(a);
      a.click();
      if (typeof a.remove === "function") {
        a.remove();
      } else if (a.parentNode && typeof a.parentNode.removeChild === "function") {
        a.parentNode.removeChild(a);
      }
      if (typeof URL.revokeObjectURL === "function") {
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    }

    this._dispatchEvent("assembly-bom-exported", {
      filename,
      mimeType,
      rowCount: this.instanceMap.size,
    });

    return payload;
  }

  /**
   * Builds the active mass and geometry export options from the current UI state.
   *
   * @returns {Object}
   */
  _bomExportOptions() {
    return {
      geometryPool: (this.scene && this.scene.geometryPool) || null,
      unit: this.massUnit,
      materialId: this.massMaterialId,
      densityGcm3: this.massDensityGcm3,
      flatPreview: this.isFlatPreview,
    };
  }

  /**
   * Serializes `this.instanceMap` to RFC 4180 CSV and triggers a local download.
   *
   * @returns {{ filename: string, mimeType: string, content: string }}
   */
  exportBomCsv() {
    const content = serializeBomCsv(
      this.instanceMap,
      this.currentDocument,
      this._bomExportOptions(),
    );
    const base = bomFilenameBase(this.currentDocument && this.currentDocument.product_name);
    return this._triggerDownload(`${base}-bom.csv`, "text/csv;charset=utf-8", content);
  }

  /**
   * Serializes `this.instanceMap` to structured JSON and triggers a local download.
   *
   * @returns {{ filename: string, mimeType: string, content: string }}
   */
  exportBomJson() {
    const content = serializeBomJson(
      this.instanceMap,
      this.currentDocument,
      this._bomExportOptions(),
    );
    const base = bomFilenameBase(this.currentDocument && this.currentDocument.product_name);
    return this._triggerDownload(`${base}-bom.json`, "application/json;charset=utf-8", content);
  }

  // --- Toolbar & Exploded View Controls --------------------------------------

  /**
   * Sets up or updates the toolbar controls (Exploded View slider).
   */
  setupToolbar() {
    if (!this.toolbarContainer) return;

    const group = this.doc.createElement("div");
    group.className = "exploded-control";

    const label = this.doc.createElement("label");
    label.className = "dim";
    label.setAttribute("for", "explode-slider");
    label.textContent = this.explodeLabel;
    group.appendChild(label);

    const input = this.doc.createElement("input");
    input.type = "range";
    input.id = "explode-slider";
    input.className = "exploded-slider";
    input.setAttribute("min", "0.0");
    input.setAttribute("max", "3.0");
    input.setAttribute("step", "0.05");
    input.value = this.explodedScale.toFixed(2);
    group.appendChild(input);

    const valSpan = this.doc.createElement("span");
    valSpan.id = "explode-value";
    valSpan.className = "explode-value";
    valSpan.textContent = this.explodedScale.toFixed(2);
    group.appendChild(valSpan);

    this.toolbarContainer.replaceChildren(group);

    this.sliderInputEl = input;
    this.sliderValEl = valSpan;

    input.addEventListener("input", (ev) => {
      const val = parseFloat(ev.target.value) || 0.0;
      this.setExplodedScale(val);
    });
  }

  /**
   * Sets the exploded view scale lambda in [0.0, 3.0].
   *
   * @param {number} scale
   * @returns {number} The clamped applied scale
   */
  setExplodedScale(scale) {
    const lambda = Math.max(0.0, Math.min(3.0, Number(scale) || 0.0));
    this.explodedScale = lambda;

    if (this.sliderInputEl) {
      this.sliderInputEl.value = String(lambda);
    }
    if (this.sliderValEl) {
      this.sliderValEl.textContent = lambda.toFixed(2);
    }

    // Update 3D scene
    if (this.scene && typeof this.scene.setExplodedScale === "function") {
      this.scene.setExplodedScale(lambda);
    }

    // Callback notification
    if (typeof this.options.onExplodeChange === "function") {
      this.options.onExplodeChange(lambda);
    }

    this._dispatchEvent("exploded-scale-changed", { scale: lambda });

    return lambda;
  }

  /**
   * Returns current exploded view scale.
   *
   * @returns {number}
   */
  getExplodedScale() {
    return this.explodedScale;
  }

  // --- Multi-Product Switcher (§4.3) -----------------------------------------

  /**
   * Configures the product switcher dropdown when multiple .CATProduct files are ingested.
   *
   * @param {any[]} products - Array of product file/catalog entries
   * @param {string|any} [activeProduct=null] - Currently active product name or entry
   */
  setProductList(products, activeProduct = null) {
    this.productsList = Array.isArray(products) ? products : [];
    if (!this.switcherContainer) return;

    if (this.productsList.length <= 1) {
      this.switcherContainer.replaceChildren();
      this.switcherSelectEl = null;
      return;
    }

    const activeName = activeProduct
      ? (typeof activeProduct === "string" ? activeProduct : activeProduct.name || activeProduct.stem)
      : null;

    const select = this.doc.createElement("select");
    select.id = "root-product-select";
    select.className = "product-select";
    select.setAttribute("aria-label", "Select root assembly product");

    for (const p of this.productsList) {
      const name = typeof p === "string" ? p : p.name || p.stem || "Product";
      const opt = this.doc.createElement("option");
      opt.value = name;
      opt.textContent = name;
      if (name === activeName) {
        opt.setAttribute("selected", "selected");
      }
      select.appendChild(opt);
    }

    this.switcherContainer.replaceChildren(select);
    this.switcherSelectEl = select;

    select.addEventListener("change", (ev) => {
      const selectedName = ev.target.value;
      const matched = this.productsList.find(
        (p) => (typeof p === "string" ? p : p.name || p.stem) === selectedName
      );
      if (typeof this.options.onSwitchProduct === "function") {
        this.options.onSwitchProduct(matched || selectedName);
      }
      this._dispatchEvent("product-switched", { product: matched || selectedName });
    });
  }

  /**
   * Resets all UI containers to idle state.
   */
  clear() {
    this.currentDocument = null;
    this.isFlatPreview = false;
    this.instanceMap.clear();
    this.visibilityMap.clear();
    this.rowCache.clear();
    this._orderedRows = [];
    this.isolatedInstanceId = null;
    this.selectedInstanceId = null;
    this.ghostOthersActive = false;
    this.explodedScale = 0.0;
    this.searchQuery = "";
    this.activeStatusFilters.clear();
    this._summaryChipButtons.clear();
    this._emptyStateEl = null;
    this._emptySummaryEl = null;
    this._emptyClearBtnEl = null;
    if (this.searchInput && this.searchInput.value !== "") {
      this.searchInput.value = "";
    }
    if (this.searchCountEl) {
      this.searchCountEl.textContent = "";
    }
    this._syncSearchClearVisibility();
    this._hideHiddenSelectionBanner();

    if (this.scene && typeof this.scene.clearSelection === "function") {
      this.scene.clearSelection();
    }
    if (this.scene && typeof this.scene.clearGhosting === "function") {
      this.scene.clearGhosting();
    }

    if (this.treeContainer) this.treeContainer.replaceChildren();
    if (this.summaryContainer) this.summaryContainer.replaceChildren();
    if (this.massRollupContainer) this.massRollupContainer.replaceChildren();
    this._massRollupDom = null;
    if (this.missingBannerContainer) {
      this.missingBannerContainer.replaceChildren();
      this.missingBannerContainer.hidden = true;
    }
    if (this.toolbarContainer) this.toolbarContainer.replaceChildren();
    if (this.switcherContainer) this.switcherContainer.replaceChildren();
    this.lastMassRollup = null;
    this._updateActionBarState();
    this.clearInspector();

    this.treeListEl = null;
    this._activeGridButton = null;
    this.sliderInputEl = null;
    this.sliderValEl = null;
    this.switcherSelectEl = null;
  }

  /**
   * Internal event dispatcher helper.
   *
   * @private
   * @param {string} eventName
   * @param {any} detail
   */
  _dispatchEvent(eventName, detail) {
    const target = this.treeContainer || (this.doc && this.doc.body) || null;
    if (!target || typeof target.dispatchEvent !== "function") return;

    // A browser only dispatches real Events; the headless mock DOM has no
    // window and takes a plain object.
    const BrowserEvent = this.doc && this.doc.defaultView && this.doc.defaultView.CustomEvent;
    const event = BrowserEvent
      ? new BrowserEvent(eventName, { detail, bubbles: true })
      : {
          type: eventName,
          detail,
          bubbles: true,
          preventDefault() {},
          stopPropagation() {},
        };
    target.dispatchEvent(event);
    if (!target.parentNode && this.doc && this.doc.body && target !== this.doc.body) {
      this.doc.body.dispatchEvent(event);
    }
  }
}
