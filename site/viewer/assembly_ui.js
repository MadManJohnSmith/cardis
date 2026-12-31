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

import {
  formatArea,
  formatDimensions,
  formatVolume,
} from "./geometry_metrics.js";

// --- 1. Classification Status & Pairing Constants (Spec §3.2) -----------------

import {
  COLOR_ASSEMBLY_PALETTE,
  computeEulerDegrees,
  normalizeHexColor,
} from "./assembly_scene.js";
import {
  DEFAULT_DENSITY_GCM3,
  DEFAULT_MATERIAL_ID,
  DEFAULT_UNIT,
  MATERIAL_PRESETS,
  computeAssemblyMassRollup,
  computeMassGrams,
  formatArea as formatMassArea,
  formatExtents,
  formatInvalidVolumeNotice,
  formatMass,
  formatPoint,
  formatVolume as formatMassVolume,
  getMaterialPreset,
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
  transparent:
    '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="11" height="11" rx="2"/><rect x="10" y="10" width="11" height="11" rx="2" stroke-dasharray="3 2"/></svg>',
};

// --- 3. Formatting & HTML Helpers --------------------------------------------

/**
 * Escapes unsafe characters for HTML embedding.
 *
 * @param {any} text
 * @returns {string}
 */
export function escapeHtml(text) {
  if (text === null || text === undefined) return "";
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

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
 * Builds a structured Bill of Materials (BOM) object from an instance map
 * and optional ProductStructureDocument metadata.
 *
 * @param {Map<string, Object>|Object[]} instanceSource
 * @param {Object|null} [currentDocument=null]
 * @returns {Object}
 */
export function buildBomData(instanceSource, currentDocument = null) {
  const records = instanceSource instanceof Map
    ? Array.from(instanceSource.values())
    : Array.isArray(instanceSource)
    ? instanceSource
    : [];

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
    };
  });

  const cleanPartCounts = {};
  for (const key of Object.keys(partCounts)) {
    cleanPartCounts[key] = partCounts[key];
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
    part_counts: cleanPartCounts,
    instances,
  };
}

/**
 * Serializes the assembly BOM to an RFC 4180 compliant CSV string.
 * Undecodable placements (and unresolved placements without finite transforms)
 * emit empty coordinate fields rather than origin zeros.
 *
 * @param {Map<string, Object>|Object[]} instanceSource
 * @param {Object|null} [currentDocument=null]
 * @returns {string}
 */
export function serializeBomCsv(instanceSource, currentDocument = null) {
  const bom = buildBomData(instanceSource, currentDocument);
  const headers = [
    "instance_name",
    "part_number",
    "quantity",
    "placement_status",
    "pairing_rule",
    "tx_mm",
    "ty_mm",
    "tz_mm",
  ];
  const lines = [headers.join(",")];

  for (const row of bom.instances) {
    const tx = row.tx_mm !== null ? formatCoordinate(row.tx_mm) : "";
    const ty = row.ty_mm !== null ? formatCoordinate(row.ty_mm) : "";
    const tz = row.tz_mm !== null ? formatCoordinate(row.tz_mm) : "";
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
      ].join(",")
    );
  }

  return lines.join("\r\n") + "\r\n";
}

/**
 * Serializes the assembly BOM to a formatted JSON string containing assembly
 * metadata, part counts, and instance rows.
 *
 * @param {Map<string, Object>|Object[]} instanceSource
 * @param {Object|null} [currentDocument=null]
 * @returns {string}
 */
export function serializeBomJson(instanceSource, currentDocument = null) {
  const bom = buildBomData(instanceSource, currentDocument);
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

/**
 * Renders an HTML string for one of the 4 canonical classification badges.
 *
 * @param {string} status - "placed" | "identity" | "unresolved" | "undecodable"
 * @param {Object} [options={}]
 * @param {string} [options.customTooltip]
 * @param {string} [options.extraClass]
 * @param {boolean} [options.includeDescription=true]
 * @returns {string}
 */
export function renderBadgeHtml(status, options = {}) {
  const norm = normalizeStatus(status);
  const cfg = BADGE_CONFIG[norm] || BADGE_CONFIG[STATUS_PLACED];
  const tooltip = options.customTooltip || cfg.tooltip;
  const extraClass = options.extraClass ? ` ${options.extraClass}` : "";
  const classes = `status-badge ${cfg.badgeClass} ${cfg.pillClass}${extraClass}`;
  const descHtml =
    options.includeDescription === false
      ? escapeHtml(cfg.label)
      : `<span class="badge-label">${escapeHtml(cfg.label)}</span><span class="sr-only">: </span><span class="badge-desc sr-only">${escapeHtml(tooltip)}</span>`;

  return `<span class="${classes}" title="${escapeHtml(tooltip)}" data-status="${norm}">${descHtml}</span>`;
}

/**
 * Generates HTML string for the Coordinate Transform Table.
 *
 * Enforces the Anti-Masking Invariant:
 * Undecodable placements NEVER display origin identity coordinates!
 *
 * @param {number[]|null} transform - 7-tuple [tx, ty, tz, qw, qx, qy, qz]
 * @param {string} status - Canonical classification status
 * @param {Object} [options={}]
 * @param {string} [options.detail] - Optional classification refusal explanation
 * @returns {string}
 */
function renderQuaternionTableHtml(transform) {
  const t = Array.isArray(transform) && transform.length >= 7
    ? transform
    : [0, 0, 0, 1, 0, 0, 0];
  return `
    <table class="transform-table" aria-label="Quaternion orientation table">
      <thead>
        <tr>
          <th colspan="4">Quaternion (w-first)</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <td>Q<sub>w</sub></td><td><code>${formatCoordinate(t[3])}</code></td>
          <td>Q<sub>x</sub></td><td><code>${formatCoordinate(t[4])}</code></td>
        </tr>
        <tr>
          <td>Q<sub>y</sub></td><td><code>${formatCoordinate(t[5])}</code></td>
          <td>Q<sub>z</sub></td><td><code>${formatCoordinate(t[6])}</code></td>
        </tr>
      </tbody>
    </table>
  `;
}

export function renderTransformTableHtml(transform, status, options = {}) {
  const norm = normalizeStatus(status);
  const detail = options.detail || "";

  if (norm === STATUS_UNDECODABLE) {
    return `
      <div class="inspector-notice bad">
        <div class="notice-title"><strong>Placement unavailable</strong></div>
        <p>The position of this part could not be read from the file. It is hidden from the 3D view rather than placed at the origin.</p>
        <details class="tech-details">
          <summary>Technical details</summary>
          <p class="dim">Transform unresolvable from binary records. Anti-masking invariant strictly enforced.</p>
          ${detail ? `<p class="notice-detail dim">${escapeHtml(detail)}</p>` : ""}
        </details>
      </div>
    `;
  }

  if (norm === STATUS_UNRESOLVED) {
    return `
      <div class="inspector-notice warn">
        <div class="notice-title"><strong>Missing part file</strong></div>
        <p>The .CATPart file for this component was not included. It remains listed in the assembly tree, but its 3D shape is not available.</p>
        ${detail ? `<details class="tech-details"><summary>Technical details</summary><p class="notice-detail dim">${escapeHtml(detail)}</p></details>` : ""}
      </div>
    `;
  }

  if (norm === STATUS_IDENTITY) {
    const euler = computeEulerDegrees([1, 0, 0, 0]);
    return `
      <div class="inspector-notice info">
        <div class="notice-title"><strong>Placed at origin</strong></div>
        <p>No separate position was stored for this part, so it is placed at the assembly origin (0, 0, 0).</p>
        <details class="tech-details">
          <summary>Technical details</summary>
          <p class="dim">No <code>_Position</code> transform declared in CATProduct pool. Placed at canonical identity origin.</p>
        </details>
      </div>
      <table class="transform-table" aria-label="Identity coordinates table">
        <caption class="sr">Identity coordinates</caption>
        <thead>
          <tr>
            <th colspan="2" scope="colgroup">Translation (mm)</th>
            <th colspan="2" scope="colgroup">Rotation (deg)</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row">X</th><td><code>0.0000 mm</code></td>
            <th scope="row">X</th><td><code>${formatCoordinate(euler.x, 1)}°</code></td>
          </tr>
          <tr>
            <th scope="row">Y</th><td><code>0.0000 mm</code></td>
            <th scope="row">Y</th><td><code>${formatCoordinate(euler.y, 1)}°</code></td>
          </tr>
          <tr>
            <th scope="row">Z</th><td><code>0.0000 mm</code></td>
            <th scope="row">Z</th><td><code>${formatCoordinate(euler.z, 1)}°</code></td>
          </tr>
        </tbody>
      </table>
    `;
  }

  // STATUS_PLACED
  const t = Array.isArray(transform) && transform.length >= 7
    ? transform
    : [0, 0, 0, 1, 0, 0, 0];

  const tx = t[0];
  const ty = t[1];
  const tz = t[2];
  const euler = computeEulerDegrees([t[3], t[4], t[5], t[6]]);

  return `
    <table class="transform-table" aria-label="Spatial coordinates table">
      <caption class="sr">Spatial coordinates</caption>
      <thead>
        <tr>
          <th colspan="2" scope="colgroup">Translation (mm)</th>
          <th colspan="2" scope="colgroup">Rotation (deg)</th>
        </tr>
      </thead>
      <tbody>
        <tr>
          <th scope="row">X</th><td><code>${formatCoordinate(tx)} mm</code></td>
          <th scope="row">X</th><td><code>${formatCoordinate(euler.x, 1)}°</code></td>
        </tr>
        <tr>
          <th scope="row">Y</th><td><code>${formatCoordinate(ty)} mm</code></td>
          <th scope="row">Y</th><td><code>${formatCoordinate(euler.y, 1)}°</code></td>
        </tr>
        <tr>
          <th scope="row">Z</th><td><code>${formatCoordinate(tz)} mm</code></td>
          <th scope="row">Z</th><td><code>${formatCoordinate(euler.z, 1)}°</code></td>
        </tr>
      </tbody>
    </table>
  `;
}

/**
 * Generates HTML string for the Summary Bar counters.
 *
 * @param {Object} counts
 * @returns {string}
 */
export function renderSummaryBarHtml(counts = {}, options = {}) {
  const total = Number(counts.total || 0);
  if (counts.flatPreview || options.flatPreview) {
    return `
    <div class="summary-chip summary-flat-preview" title="Flat mesh preview (world-space geometry)">
      <span class="chip-val">${total}</span>
      <span class="chip-label">part${total === 1 ? "" : "s"} · Flat mesh preview</span>
    </div>
  `;
  }
  const placed = Number(counts.placed || 0);
  const identity = Number(counts.identity || 0);
  const unresolved = Number(counts.unresolved || 0);
  const undecodable = Number(counts.undecodable || 0);

  return `
    <div class="summary-chip summary-total" title="Total declared instances">
      <span class="chip-label">Total</span>
      <span class="chip-val">${total}</span>
      <span class="sr-only"> — </span>
      <span class="chip-desc sr-only">Total declared instances</span>
    </div>
    <div class="summary-chip summary-placed pill good badge-placed" title="Parts placed with a 3D position">
      <span class="chip-label">Placed</span>
      <span class="chip-val">${placed}</span>
      <span class="sr-only"> — </span>
      <span class="chip-desc sr-only">Parts placed with a 3D position</span>
    </div>
    <div class="summary-chip summary-identity pill neutral badge-identity" title="Parts placed at the assembly origin">
      <span class="chip-label">Identity</span>
      <span class="chip-val">${identity}</span>
      <span class="sr-only"> — </span>
      <span class="chip-desc sr-only">Parts placed at the assembly origin</span>
    </div>
    <div class="summary-chip summary-unresolved pill warn badge-unresolved" title="Part files missing from the loaded files">
      <span class="chip-label">Unresolved</span>
      <span class="chip-val">${unresolved}</span>
      <span class="sr-only"> — </span>
      <span class="chip-desc sr-only">Part files missing from the loaded files</span>
    </div>
    <div class="summary-chip summary-undecodable pill bad badge-undecodable" title="Parts whose position could not be read (hidden instead of placed at origin)">
      <span class="chip-label">Undecodable</span>
      <span class="chip-val">${undecodable}</span>
      <span class="sr-only"> — </span>
      <span class="chip-desc sr-only">Parts whose position could not be read (hidden instead of placed at origin)</span>
    </div>
  `;
}

/**
 * Generates HTML string for the inline Missing parts recovery banner.
 *
 * @param {string[]|number} missingPartNames - Deduplicated list of missing part names (or count)
 * @returns {string}
 */
export function renderMissingPartsBannerHtml(missingPartNames = []) {
  const count = Array.isArray(missingPartNames)
    ? missingPartNames.length
    : Math.max(0, Number(missingPartNames) || 0);
  if (count <= 0) return "";
  const label = `${count} missing part${count === 1 ? "" : "s"} not in catalog`;
  return `
    <p class="missing-parts-msg">${escapeHtml(label)}</p>
    <div class="missing-parts-actions">
      <button class="missing-parts-add-btn" type="button">Add missing files</button>
      <button class="missing-parts-folder-btn" type="button">Select folder</button>
    </div>
  `;
}

/**
 * Generates HTML string for the Root Product Row.
 *
 * @param {Object} rootInfo
 * @param {Object} [counts={}]
 * @param {Object} [options={}]
 * @returns {string}
 */
export function renderRootRowHtml(rootInfo = {}, counts = {}, options = {}) {
  const name = rootInfo.name || "Assembly Root";
  const ver = rootInfo.detectedVersion ? ` (${escapeHtml(rootInfo.detectedVersion)})` : "";
  const total = Number(counts.total || 0);
  const flatPreview = Boolean(rootInfo.flatPreview || counts.flatPreview || options.flatPreview);
  if (flatPreview) {
    return `
    <div class="tree-root-row" data-root-name="${escapeHtml(name)}">
      <div class="root-info">
        <div class="root-title">
          <span class="root-icon">${SVG_ICONS.assembly}</span>
          <strong class="root-name">${escapeHtml(name)}</strong>
        </div>
        <div class="root-counts dim">
          <span>${total} part${total === 1 ? "" : "s"} · Flat mesh preview</span>
        </div>
      </div>
    </div>
  `;
  }
  const placed = Number(counts.placed || 0);
  const identity = Number(counts.identity || 0);
  const unresolved = Number(counts.unresolved || 0);
  const undecodable = Number(counts.undecodable || 0);
  const breakdown = options.flatPreview
    ? `(${identity} identity)`
    : `(${placed} placed, ${identity} identity, ${unresolved} unresolved, ${undecodable} undecodable)`;

  return `
    <div class="tree-root-row" data-root-name="${escapeHtml(name)}">
      <div class="root-info">
        <div class="root-title">
          <span class="root-icon">${SVG_ICONS.assembly}</span>
          <strong class="root-name">${escapeHtml(name)}</strong>
          <span class="root-ver dim">${ver}</span>
        </div>
        <div class="root-counts dim">
          <span>${total} instance${total === 1 ? "" : "s"}</span>
          <span class="count-breakdown">${breakdown}</span>
        </div>
      </div>
    </div>
  `;
}

/**
 * Generates HTML string for an individual tree node list item.
 *
 * @param {Object} instance - ProductInstanceRecord
 * @param {Object} [options={}]
 * @returns {string}
 */
export function renderTreeNodeHtml(instance, options = {}) {
  if (!instance || !instance.instance_name) return "";

  const name = String(instance.instance_name);
  const pn = String(instance.part_number || "");
  const normStatus = normalizeStatus(instance.placement_status);
  const isUnresolved = normStatus === STATUS_UNRESOLVED;
  const isSpatial = normStatus === STATUS_PLACED || normStatus === STATUS_IDENTITY;

  const isVisible = options.visible !== false && !isUnresolved;
  const isIsolated = !!options.isolated;
  const isSelected = !!options.selected;
  const isTransparent = !!options.transparent && isSpatial;
  const customColor = isSpatial ? normalizeHexColor(options.color) : null;

  const disabledAttr = isUnresolved ? " disabled" : "";
  const appearanceDisabledAttr = !isSpatial ? " disabled" : "";
  const visIcon = isVisible ? SVG_ICONS.eyeOpen : SVG_ICONS.eyeClosed;
  const visTitle = isUnresolved
    ? "Part missing from catalog"
    : isVisible
    ? "Hide instance"
    : "Show instance";

  const isolateTitle = isUnresolved
    ? "Part missing from catalog"
    : isIsolated
    ? "Restore all instances"
    : "Isolate instance";

  const transTitle = !isSpatial
    ? "Part missing from catalog"
    : isTransparent
    ? "Make solid"
    : "Make transparent";
  const colorTitle = !isSpatial
    ? "Part missing from catalog"
    : customColor
    ? `Custom color (${customColor})`
    : "Set custom color";

  const selectedClass = isSelected ? " selected" : "";
  const isolatedClass = isIsolated ? " is-isolated" : "";
  const hiddenClass = !isVisible && !isUnresolved ? " is-hidden" : "";
  const transClass = isTransparent ? " is-transparent" : "";
  const colorClass = customColor ? " has-color" : "";
  const swatchStyle = customColor ? ` style="background-color: ${escapeHtml(customColor)}"` : "";
  const selectedAttr = isSelected ? "true" : "false";
  const visPressedAttr = isVisible ? "true" : "false";
  const isoPressedAttr = isIsolated ? "true" : "false";
  const transPressedAttr = isTransparent ? "true" : "false";
  const browseHtml = isUnresolved
    ? `<button class="inst-browse-btn" type="button" tabindex="-1" data-instance-id="${escapeHtml(name)}" data-part-number="${escapeHtml(pn)}" aria-label="Browse for missing part ${escapeHtml(pn || name)}" title="Browse for missing .CATPart file">Browse</button>`
    : "";
  const flatPreview = Boolean(options.flatPreview || instance.flat_preview || instance.is_flat_preview);
  const showPartNumber = !flatPreview || (pn && pn !== name);
  const badgeHtml = flatPreview && !isUnresolved
    ? `<span class="status-badge badge-mesh pill" title="Flat world-space mesh preview" data-status="mesh">Mesh</span>`
    : renderBadgeHtml(normStatus);
  const currentAttr = isSelected ? ' aria-current="true"' : "";
  const statusDescId = getStatusDescriptionId(normStatus);

  return `
    <li class="tree-node status-${normStatus}${selectedClass}" role="row" aria-selected="${selectedAttr}" data-instance-id="${escapeHtml(name)}" data-part-number="${escapeHtml(pn)}" data-status="${normStatus}">
      <div class="node-row" role="presentation">
        <span class="node-cell node-cell-vis" role="gridcell">
          <button class="inst-vis-toggle icon-btn${hiddenClass}" type="button"${disabledAttr} aria-pressed="${visPressedAttr}" tabindex="-1" title="${visTitle}" aria-label="Toggle visibility for ${escapeHtml(name)}" data-instance-id="${escapeHtml(name)}">
            ${visIcon}
          </button>
        </span>
        <span class="node-cell node-cell-iso" role="gridcell">
          <button class="inst-isolate-btn icon-btn${isolatedClass}" type="button"${disabledAttr} aria-pressed="${isoPressedAttr}" tabindex="-1" title="${isolateTitle}" aria-label="Isolate ${escapeHtml(name)}" data-instance-id="${escapeHtml(name)}">
            ${SVG_ICONS.crosshair}
          </button>
        </span>
        <span class="node-cell node-cell-select" role="gridcell">
          <button class="node-select-btn" type="button"${currentAttr} aria-describedby="${statusDescId}" tabindex="-1" data-instance-id="${escapeHtml(name)}">
            <span class="inst-name">${escapeHtml(name)}</span>
            ${showPartNumber ? `<span class="part-number dim">(${escapeHtml(pn)})</span>` : ""}
          </button>
        </span>
        <span class="node-cell node-cell-trans" role="gridcell">
          <button class="inst-trans-toggle icon-btn${transClass}" type="button"${appearanceDisabledAttr} aria-pressed="${transPressedAttr}" tabindex="-1" title="${transTitle}" aria-label="Toggle transparency for ${escapeHtml(name)}" data-instance-id="${escapeHtml(name)}">
            ${SVG_ICONS.transparent}
          </button>
        </span>
        <span class="node-cell node-cell-color" role="gridcell">
          <button class="inst-color-btn icon-btn${colorClass}" type="button"${appearanceDisabledAttr} tabindex="-1" title="${escapeHtml(colorTitle)}" aria-label="Set color for ${escapeHtml(name)}" data-instance-id="${escapeHtml(name)}">
            <span class="inst-color-swatch"${swatchStyle} aria-hidden="true"></span>
          </button>
        </span>
        <span class="node-cell node-cell-status" role="gridcell">
          ${badgeHtml}
          ${browseHtml}
        </span>
      </div>
    </li>
  `;
}

/**
 * Renders the Geometry metrics section HTML for the Instance Inspector.
 *
 * @param {Object|null} metrics
 * @param {boolean} [loading=false]
 * @returns {string}
 */
export function renderGeometryMetricsHtml(metrics, loading = false) {
  if (loading) {
    return `
      <div class="inspector-section inspector-geometry">
        <div class="section-title">Geometry</div>
        <p class="dim">Computing geometric properties…</p>
      </div>
    `;
  }
  if (!metrics) return "";
  const verts = Number(metrics.vertexCount || 0).toLocaleString("en-US");
  const tris = Number(metrics.triangleCount || 0).toLocaleString("en-US");
  const dims = formatDimensions(metrics.dimensions, true);
  const area = formatArea(metrics.surfaceArea);
  const volText = formatVolume(metrics);
  const volClass = metrics.volume === null ? "kv-val geom-unavailable" : "kv-val";

  return `
    <div class="inspector-section inspector-geometry">
      <div class="section-title">Geometry</div>
      <div class="inspector-kv">
        <div class="kv-row">
          <span class="kv-key">Vertices</span>
          <span class="kv-val"><code>${escapeHtml(verts)}</code></span>
        </div>
        <div class="kv-row">
          <span class="kv-key">Triangles</span>
          <span class="kv-val"><code>${escapeHtml(tris)}</code></span>
        </div>
        <div class="kv-row">
          <span class="kv-key">Dimensions (X × Y × Z)</span>
          <span class="kv-val"><code>${escapeHtml(dims)}</code></span>
        </div>
        <div class="kv-row">
          <span class="kv-key">Surface area</span>
          <span class="kv-val"><code>${escapeHtml(area)}</code></span>
        </div>
        <div class="kv-row">
          <span class="kv-key">Enclosed volume</span>
          <span class="${volClass}"><code>${escapeHtml(volText)}</code></span>
        </div>
      </div>
      <p class="geom-unit-note dim">Computed in browser from decoded mesh (file units, most likely mm).</p>
    </div>
  `;
}

/**
 * Generates HTML string for the Instance Inspector sidebar panel.
 *
 * @param {Object} instance - ProductInstanceRecord
 * @param {Object} [options={}]
 * @returns {string}
 */
export function renderInspectorHtml(instance, options = {}) {
  if (!instance) {
    return `
      <div class="inspector-empty">
        <p class="dim">Select a part in the tree to view its position and orientation.</p>
      </div>
    `;
  }

  const name = instance.instance_name || "Unknown Instance";
  const pn = instance.part_number || "—";
  const normStatus = normalizeStatus(instance.placement_status);
  const flatPreview = Boolean(options.flatPreview || instance.flat_preview || instance.is_flat_preview);
  const hasVertices = Number.isFinite(instance.vertex_count);
  const hasTriangles = Number.isFinite(instance.triangle_count);

  if (flatPreview) {
    const hasCounts = hasVertices && hasTriangles;
    const geomText = hasCounts
      ? `${Number(instance.vertex_count).toLocaleString("en-US")} vertices · ${Number(instance.triangle_count).toLocaleString("en-US")} triangles`
      : null;
    const note = instance.preview_note || options.previewNote || DEFAULT_FLAT_PREVIEW_NOTE;
    return `
    <div class="inspector-content" data-instance-id="${escapeHtml(name)}">
      <div class="inspector-header">
        <h3 class="inspector-title">${escapeHtml(name)}</h3>
        <span class="status-badge badge-mesh pill" title="Flat world-space mesh preview" data-status="mesh">Mesh</span>
      </div>
      <div class="inspector-kv">
        <div class="kv-row">
          <span class="kv-key">Part Number</span>
          <span class="kv-val"><code>${escapeHtml(pn)}</code></span>
        </div>
        <div class="kv-row">
          <span class="kv-key">Mode</span>
          <span class="kv-val">Flat mesh preview (world-space geometry)</span>
        </div>
        ${geomText ? `
        <div class="kv-row">
          <span class="kv-key">Geometry</span>
          <span class="kv-val"><code>${escapeHtml(geomText)}</code></span>
        </div>` : ""}
      </div>
      <div class="inspector-notice flat-preview-notice">
        <p>${escapeHtml(note)}</p>
      </div>
    </div>
  `;
  }
  const statusLabel = (BADGE_CONFIG[normStatus] || BADGE_CONFIG[STATUS_PLACED]).label;
  const rule = instance.pairing_rule || "triple";
  const tag = instance.object_tag !== undefined && instance.object_tag !== null
    ? `0x${instance.object_tag.toString(16)} (${instance.object_tag})`
    : null;
  const detail = instance.classification_detail || options.classificationDetail || "";
  const metrics = options.metrics || instance.geometry_metrics || null;
  const geomHtml = renderGeometryMetricsHtml(metrics, !!options.metricsLoading);
  const quatHtml = normStatus === STATUS_PLACED
    ? renderQuaternionTableHtml(instance.transform)
    : normStatus === STATUS_IDENTITY
      ? renderQuaternionTableHtml([0, 0, 0, 1, 0, 0, 0])
      : "";

  return `
    <div class="inspector-content" data-instance-id="${escapeHtml(name)}">
      <div class="inspector-header">
        <h3 class="inspector-title">${escapeHtml(name)}</h3>
        ${renderBadgeHtml(normStatus)}
      </div>
      <div class="inspector-kv">
        <div class="kv-row">
          <span class="kv-key">Part Number</span>
          <span class="kv-val"><code>${escapeHtml(pn)}</code></span>
        </div>
        ${hasVertices ? `
        <div class="kv-row">
          <span class="kv-key">Mesh Vertices</span>
          <span class="kv-val"><code>${escapeHtml(instance.vertex_count.toLocaleString("en-US"))}</code></span>
        </div>` : ""}
        ${hasTriangles ? `
        <div class="kv-row">
          <span class="kv-key">Mesh Triangles</span>
          <span class="kv-val"><code>${escapeHtml(instance.triangle_count.toLocaleString("en-US"))}</code></span>
        </div>` : ""}
        <div class="kv-row">
          <span class="kv-key">Placement</span>
          <span class="kv-val">${escapeHtml(statusLabel)}</span>
        </div>
      </div>
      ${geomHtml}
      <div class="inspector-section">
        <div class="section-title">Position &amp; orientation</div>
        ${renderTransformTableHtml(instance.transform, normStatus, { detail })}
      </div>
      <details class="tech-details">
        <summary>Technical details</summary>
        <div class="tech-details-body">
          <div class="inspector-kv">
            <div class="kv-row">
              <span class="kv-key">Pairing Rule</span>
              <span class="kv-val"><code>${escapeHtml(rule)}</code></span>
            </div>
            <div class="kv-row">
              <span class="kv-key">Classification</span>
              <span class="kv-val"><code>${escapeHtml(normStatus)}</code></span>
            </div>
            ${tag ? `
            <div class="kv-row">
              <span class="kv-key">Object Tag</span>
              <span class="kv-val"><code>${escapeHtml(tag)}</code></span>
            </div>` : ""}
          </div>
          ${quatHtml}
        </div>
      </details>
    </div>
  `;
}

// --- 4. Lightweight Headless DOM Fallback for Testing ------------------------

/**
 * Creates a minimal DOM element mock when running outside the browser (e.g. Node tests).
 *
 * @param {string} tag
 * @param {any} [ownerDoc=null]
 * @returns {any}
 */
export function createMockElement(tag, ownerDoc = null) {
  const tagName = String(tag).toUpperCase();
  const attributes = new Map();
  const listeners = new Map();
  const children = [];
  const classSet = new Set();

  const el = {
    tagName,
    nodeType: 1,
    ownerDocument: ownerDoc,
    parentNode: null,
    parentElement: null,
    style: {},
    dataset: {},
    value: "",
    disabled: false,
    checked: false,
    title: "",
    hidden: false,

    get className() {
      return Array.from(classSet).join(" ");
    },
    set className(val) {
      classSet.clear();
      if (val) {
        for (const c of String(val).trim().split(/\s+/)) {
          if (c) classSet.add(c);
        }
        attributes.set("class", Array.from(classSet).join(" "));
      } else {
        attributes.delete("class");
      }
    },

    classList: {
      add(...classes) {
        for (const c of classes) if (c) classSet.add(c);
        attributes.set("class", Array.from(classSet).join(" "));
      },
      remove(...classes) {
        for (const c of classes) classSet.delete(c);
        attributes.set("class", Array.from(classSet).join(" "));
      },
      toggle(c, force) {
        let res = false;
        if (force === true) {
          classSet.add(c);
          res = true;
        } else if (force === false) {
          classSet.delete(c);
          res = false;
        } else if (classSet.has(c)) {
          classSet.delete(c);
          res = false;
        } else {
          classSet.add(c);
          res = true;
        }
        attributes.set("class", Array.from(classSet).join(" "));
        return res;
      },
      contains(c) {
        return classSet.has(c);
      },
    },

    setAttribute(k, v) {
      const key = String(k).toLowerCase();
      const val = String(v);
      attributes.set(key, val);
      if (key === "class") el.className = val;
      if (key === "id") el.id = val;
      if (key === "value") el.value = val;
      if (key === "disabled") el.disabled = true;
      if (key === "hidden") el.hidden = true;
      if (key.startsWith("data-")) {
        const camel = key.slice(5).replace(/-([a-z])/g, (_, g) => g.toUpperCase());
        el.dataset[camel] = val;
      }
    },

    getAttribute(k) {
      const key = String(k).toLowerCase();
      if (key === "class") return el.className;
      if (key === "id") return el.id || null;
      if (key === "value") return el.value || null;
      return attributes.has(key) ? attributes.get(key) : null;
    },

    hasAttribute(k) {
      return attributes.has(String(k).toLowerCase());
    },

    removeAttribute(k) {
      const key = String(k).toLowerCase();
      attributes.delete(key);
      if (key === "disabled") el.disabled = false;
      if (key === "hidden") el.hidden = false;
    },

    get children() {
      return children.filter((c) => c && c.nodeType === 1);
    },

    get childNodes() {
      return [...children];
    },

    appendChild(child) {
      if (!child) return child;
      child.parentNode = el;
      child.parentElement = el;
      children.push(child);
      return child;
    },

    removeChild(child) {
      const idx = children.indexOf(child);
      if (idx !== -1) {
        children.splice(idx, 1);
        child.parentNode = null;
        child.parentElement = null;
      }
      return child;
    },

    replaceChildren(...newChildren) {
      for (const c of children) {
        c.parentNode = null;
        c.parentElement = null;
      }
      children.length = 0;
      for (const c of newChildren) {
        if (c) el.appendChild(c);
      }
    },

    addEventListener(event, fn) {
      const e = String(event).toLowerCase();
      if (!listeners.has(e)) listeners.set(e, []);
      listeners.get(e).push(fn);
    },

    removeEventListener(event, fn) {
      const e = String(event).toLowerCase();
      if (listeners.has(e)) {
        const list = listeners.get(e);
        const idx = list.indexOf(fn);
        if (idx !== -1) list.splice(idx, 1);
      }
    },

    dispatchEvent(ev) {
      const type = (ev && ev.type ? ev.type : String(ev)).toLowerCase();
      if (ev && !ev.target) ev.target = el;
      if (ev && !ev.currentTarget) ev.currentTarget = el;
      if (listeners.has(type)) {
        for (const fn of listeners.get(type)) {
          fn.call(el, ev);
        }
      }
      if (ev && ev.bubbles && el.parentNode && typeof el.parentNode.dispatchEvent === "function") {
        el.parentNode.dispatchEvent(ev);
      }
      return true;
    },

    click() {
      const ev = {
        type: "click",
        target: el,
        currentTarget: el,
        preventDefault() {},
        stopPropagation() {},
        bubbles: true,
      };
      el.dispatchEvent(ev);
    },

    focus() {
      if (el.disabled) return;
      if (ownerDoc) ownerDoc.activeElement = el;
      el.dispatchEvent({
        type: "focusin",
        target: el,
        currentTarget: el,
        preventDefault() {},
        stopPropagation() {},
        bubbles: true,
      });
    },

    closest(selector) {
      let cur = el;
      while (cur) {
        if (elementMatches(cur, selector)) return cur;
        cur = cur.parentElement;
      }
      return null;
    },

    _rawHtml: "",
    get innerHTML() {
      if (children.length > 0) {
        return children
          .map((c) => {
            if (c.outerHTML) return c.outerHTML;
            return c.textContent || "";
          })
          .join("");
      }
      return el._rawHtml;
    },
    set innerHTML(html) {
      el._rawHtml = String(html);
      // Clear children
      children.length = 0;
    },

    get outerHTML() {
      const tag = el.tagName.toLowerCase();
      const attrStrs = [];
      for (const [k, v] of attributes) {
        attrStrs.push(`${k}="${escapeHtml(v)}"`);
      }
      const attrPart = attrStrs.length > 0 ? " " + attrStrs.join(" ") : "";
      return `<${tag}${attrPart}>${el.innerHTML}</${tag}>`;
    },

    _text: "",
    get textContent() {
      if (children.length > 0) {
        return children.map((c) => c.textContent).join("");
      }
      return el._text || el._rawHtml.replace(/<[^>]+>/g, "");
    },
    set textContent(txt) {
      el._text = String(txt);
      el._rawHtml = escapeHtml(txt);
      children.length = 0;
    },

    querySelector(selector) {
      return queryMock(el, selector)[0] || null;
    },

    querySelectorAll(selector) {
      return queryMock(el, selector);
    },

    closest(selector) {
      const selectors = String(selector)
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      let cur = el;
      while (cur && cur.nodeType === 1) {
        for (const s of selectors) {
          if (elementMatches(cur, s)) return cur;
        }
        cur = cur.parentNode;
      }
      return null;
    },
  };

  return el;
}

/**
 * Minimal selector matcher for mock elements.
 * Supports: tag, #id, .class, [attr], [attr="val"]
 */
function elementMatches(el, sel) {
  if (!el || el.nodeType !== 1) return false;
  let s = sel.trim();
  if (s === "*") return true;

  // 1. Extract and test all [attr=val] or [attr] segments
  const attrRegex = /\[([^\]]+)\]/g;
  let match;
  while ((match = attrRegex.exec(s)) !== null) {
    const inner = match[1].trim();
    const eqIdx = inner.indexOf("=");
    if (eqIdx === -1) {
      if (!el.hasAttribute(inner)) return false;
    } else {
      const attr = inner.slice(0, eqIdx).trim();
      let val = inner.slice(eqIdx + 1).trim();
      if ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'"))) {
        val = val.slice(1, -1);
      }
      if (el.getAttribute(attr) !== val) return false;
    }
  }
  // Strip attribute selectors
  s = s.replace(attrRegex, "").trim();
  if (!s) return true;

  // 2. Extract and test #id
  const hashIdx = s.indexOf("#");
  if (hashIdx !== -1) {
    const afterHash = s.slice(hashIdx + 1).split(".")[0];
    if (el.id !== afterHash) return false;
    s = s.slice(0, hashIdx) + s.slice(hashIdx + 1 + afterHash.length);
  }
  if (!s) return true;

  // 3. Extract and test .classes and tag
  const dotParts = s.split(".");
  const tagPart = dotParts[0].trim();
  if (tagPart && el.tagName.toLowerCase() !== tagPart.toLowerCase()) {
    return false;
  }

  for (let i = 1; i < dotParts.length; i++) {
    const c = dotParts[i].trim();
    if (c && !el.classList.contains(c)) return false;
  }

  return true;
}

function queryMock(root, selector) {
  const results = [];
  const parts = selector.trim().split(/\s+/);
  if (parts.length === 0) return results;

  function walk(node) {
    for (const child of node.children) {
      let matches = false;
      if (parts.length === 1) {
        matches = elementMatches(child, parts[0]);
      } else {
        if (elementMatches(child, parts[parts.length - 1])) {
          matches = true;
        }
      }
      if (matches) results.push(child);
      walk(child);
    }
  }

  walk(root);
  return results;
}

/**
 * Creates a minimal headless Document mock.
 */
export function createMinimalDocument() {
  const doc = {
    activeElement: null,
    createElement(tag) {
      return createMockElement(tag, doc);
    },
    getElementById(id) {
      return queryMock(doc.body, `#${id}`)[0] || null;
    },
    querySelector(sel) {
      return queryMock(doc.body, sel)[0] || null;
    },
    querySelectorAll(sel) {
      return queryMock(doc.body, sel);
    },
  };
  doc.body = createMockElement("BODY", doc);
  doc.activeElement = doc.body;
  return doc;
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
  const d = doc || (typeof document !== "undefined" ? document : createMinimalDocument());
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
  const d = doc || (typeof document !== "undefined" ? document : createMinimalDocument());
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
  const d = doc || (typeof document !== "undefined" ? document : createMinimalDocument());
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
  const d = doc || (typeof document !== "undefined" ? document : createMinimalDocument());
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

/**
 * Creates an individual tree node list item DOM element.
 *
 * @param {Object} instance - ProductInstanceRecord
 * @param {Object} [options={}]
 * @param {any} [doc=null]
 * @returns {any}
 */
function _createTreeNodeParts(instance, options = {}, doc = null) {
  const d = doc || (typeof document !== "undefined" ? document : createMinimalDocument());
  const name = String(instance.instance_name);
  const pn = String(instance.part_number || "");
  const normStatus = normalizeStatus(instance.placement_status);
  const isUnresolved = normStatus === STATUS_UNRESOLVED;
  const isSpatial = normStatus === STATUS_PLACED || normStatus === STATUS_IDENTITY;
  const isVisible = options.visible !== false && !isUnresolved;
  const isIsolated = !!options.isolated;
  const isSelected = !!options.selected;
  const isTransparent = !!options.transparent && isSpatial;
  const customColor = isSpatial ? normalizeHexColor(options.color) : null;

  const li = d.createElement("li");
  li.className = `tree-node status-${normStatus}${isSelected ? " selected" : ""}`;
  li.setAttribute("data-instance-id", name);
  li.setAttribute("data-part-number", pn);
  li.setAttribute("data-status", normStatus);
  li.setAttribute("role", "row");
  li.setAttribute("aria-selected", isSelected ? "true" : "false");

  const row = d.createElement("div");
  row.className = "node-row";
  row.setAttribute("role", "presentation");

  // Visibility button cell (both SVG states rendered once; CSS switches via .is-hidden / :disabled)
  const visCell = d.createElement("span");
  visCell.className = "node-cell node-cell-vis";
  visCell.setAttribute("role", "gridcell");

  const visBtn = d.createElement("button");
  visBtn.type = "button";
  visBtn.className = `inst-vis-toggle icon-btn${!isVisible && !isUnresolved ? " is-hidden" : ""}`;
  visBtn.setAttribute("data-instance-id", name);
  visBtn.setAttribute("aria-label", `Toggle visibility for ${name}`);
  visBtn.setAttribute("aria-pressed", String(isVisible));
  visBtn.setAttribute("tabindex", "-1");
  if (isUnresolved) {
    visBtn.disabled = true;
    visBtn.title = "Part missing from catalog";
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
  if (isUnresolved) {
    isoBtn.disabled = true;
    isoBtn.title = "Part missing from catalog";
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

  const nameSpan = d.createElement("span");
  nameSpan.className = "inst-name";
  nameSpan.textContent = name;
  selBtn.appendChild(nameSpan);

  const flatPreview = Boolean(options.flatPreview || instance.flat_preview || instance.is_flat_preview);
  if (!flatPreview || (pn && pn !== name)) {
    const pnSpan = d.createElement("span");
    pnSpan.className = "part-number dim";
    pnSpan.textContent = `(${pn})`;
    selBtn.appendChild(pnSpan);
  }

  selCell.appendChild(selBtn);
  row.appendChild(selCell);

  // Per-instance transparency toggle cell
  const transCell = d.createElement("span");
  transCell.className = "node-cell node-cell-trans";
  transCell.setAttribute("role", "gridcell");

  const transBtn = d.createElement("button");
  transBtn.type = "button";
  transBtn.className = `inst-trans-toggle icon-btn${isTransparent ? " is-transparent" : ""}`;
  transBtn.setAttribute("data-instance-id", name);
  transBtn.setAttribute("aria-label", `Toggle transparency for ${name}`);
  transBtn.setAttribute("aria-pressed", String(isTransparent));
  transBtn.setAttribute("tabindex", "-1");
  if (!isSpatial) {
    transBtn.disabled = true;
    transBtn.title = "Part missing from catalog";
  } else {
    transBtn.title = isTransparent ? "Make solid" : "Make transparent";
  }
  transBtn.innerHTML = SVG_ICONS.transparent;
  transCell.appendChild(transBtn);
  row.appendChild(transCell);

  // Per-instance color swatch trigger cell
  const colorCell = d.createElement("span");
  colorCell.className = "node-cell node-cell-color";
  colorCell.setAttribute("role", "gridcell");

  const colorBtn = d.createElement("button");
  colorBtn.type = "button";
  colorBtn.className = `inst-color-btn icon-btn${customColor ? " has-color" : ""}`;
  colorBtn.setAttribute("data-instance-id", name);
  colorBtn.setAttribute("aria-label", `Set color for ${name}`);
  colorBtn.setAttribute("tabindex", "-1");
  if (!isSpatial) {
    colorBtn.disabled = true;
    colorBtn.title = "Part missing from catalog";
  } else {
    colorBtn.title = customColor ? `Custom color (${customColor})` : "Set custom color";
  }

  const colorSwatch = d.createElement("span");
  colorSwatch.className = "inst-color-swatch";
  colorSwatch.setAttribute("aria-hidden", "true");
  if (customColor) {
    colorSwatch.style.backgroundColor = customColor;
  }
  colorBtn.appendChild(colorSwatch);
  colorCell.appendChild(colorBtn);
  row.appendChild(colorCell);

  // Status Badge cell
  const badgeCell = d.createElement("span");
  badgeCell.className = "node-cell node-cell-status";
  badgeCell.setAttribute("role", "gridcell");

  if (flatPreview && !isUnresolved) {
    const meshBadge = d.createElement("span");
    meshBadge.className = "status-badge badge-mesh pill";
    meshBadge.title = "Flat world-space mesh preview";
    meshBadge.setAttribute("data-status", "mesh");
    meshBadge.textContent = "Mesh";
    badgeCell.appendChild(meshBadge);
  } else {
    const badgeEl = createBadgeElement(normStatus, { ...options, includeDescription: true }, d);
    badgeCell.appendChild(badgeEl);
  }
  // Inline Browse recovery button for unresolved instances (inside status gridcell)
  if (isUnresolved) {
    const browseBtn = d.createElement("button");
    browseBtn.type = "button";
    browseBtn.className = "inst-browse-btn";
    browseBtn.setAttribute("tabindex", "-1");
    browseBtn.setAttribute("data-instance-id", name);
    browseBtn.setAttribute("data-part-number", pn);
    browseBtn.setAttribute("aria-label", `Browse for missing part ${pn || name}`);
    browseBtn.title = "Browse for missing .CATPart file";
    browseBtn.textContent = "Browse";
    badgeCell.appendChild(browseBtn);
  }
  row.appendChild(badgeCell);

  li.appendChild(row);
  return { row: li, visBtn, isoBtn, selBtn, transBtn, colorBtn, colorSwatch };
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
  const d = doc || (typeof document !== "undefined" ? document : createMinimalDocument());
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
  const d = doc || (typeof document !== "undefined" ? document : createMinimalDocument());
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
  const d = doc || (typeof document !== "undefined" ? document : createMinimalDocument());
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

  if (flatPreview) {
    appendKvRow(kv, "Part Number", pn, true);
    appendKvRow(kv, "Mode", "Flat mesh preview (world-space geometry)", false);
    if (Number.isFinite(instance.vertex_count) && Number.isFinite(instance.triangle_count)) {
      const vStr = Number(instance.vertex_count).toLocaleString("en-US");
      const tStr = Number(instance.triangle_count).toLocaleString("en-US");
      appendKvRow(kv, "Geometry", `${vStr} vertices · ${tStr} triangles`, true);
    }
    content.appendChild(kv);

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

  // Geometry metrics section (when cached or computing for resolved parts)
  const metrics = options.metrics || instance.geometry_metrics || null;
  if (options.metricsLoading || metrics) {
    const geomSection = d.createElement("div");
    geomSection.className = "inspector-section inspector-geometry";
    const geomTitle = d.createElement("div");
    geomTitle.className = "section-title";
    geomTitle.textContent = "Geometry";
    geomSection.appendChild(geomTitle);

    if (options.metricsLoading && !metrics) {
      const p = d.createElement("p");
      p.className = "dim";
      p.textContent = "Computing geometric properties…";
      geomSection.appendChild(p);
    } else if (metrics) {
      const gkv = d.createElement("div");
      gkv.className = "inspector-kv";

      function addGeomRow(k, v, unavailable = false) {
        const row = d.createElement("div");
        row.className = "kv-row";
        const keyEl = d.createElement("span");
        keyEl.className = "kv-key";
        keyEl.textContent = k;
        const valEl = d.createElement("span");
        valEl.className = unavailable ? "kv-val geom-unavailable" : "kv-val";
        const code = d.createElement("code");
        code.textContent = v;
        valEl.appendChild(code);
        row.appendChild(keyEl);
        row.appendChild(valEl);
        gkv.appendChild(row);
      }

      addGeomRow("Vertices", Number(metrics.vertexCount || 0).toLocaleString("en-US"));
      addGeomRow("Triangles", Number(metrics.triangleCount || 0).toLocaleString("en-US"));
      addGeomRow("Dimensions (X × Y × Z)", formatDimensions(metrics.dimensions, true));
      addGeomRow("Surface area", formatArea(metrics.surfaceArea));
      addGeomRow("Enclosed volume", formatVolume(metrics), metrics.volume === null);
      geomSection.appendChild(gkv);

      const note = d.createElement("p");
      note.className = "geom-unit-note dim";
      note.textContent = "Computed in browser from decoded mesh (file units, most likely mm).";
      geomSection.appendChild(note);
    }
    content.appendChild(geomSection);
  }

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

  // Geometric & mass properties section (when summary/massProperties are available)
  const instSummary = options.summary || null;
  const instMassProps =
    options.massProperties ||
    (instSummary && instSummary.mass_properties) ||
    null;
  const instBbox =
    options.boundingBox ||
    (instSummary && instSummary.bounding_box) ||
    null;
  const unit = options.unit || DEFAULT_UNIT;
  const densityGcm3 =
    typeof options.densityGcm3 === "number" && Number.isFinite(options.densityGcm3)
      ? options.densityGcm3
      : DEFAULT_DENSITY_GCM3;

  if (
    (normStatus === STATUS_PLACED || normStatus === STATUS_IDENTITY) &&
    (instMassProps || instBbox)
  ) {
    const massSection = d.createElement("div");
    massSection.className = "inspector-section inspector-mass-section";
    const massTitle = d.createElement("div");
    massTitle.className = "section-title";
    massTitle.textContent = "Geometric & mass properties";
    massSection.appendChild(massTitle);

    const massKv = d.createElement("div");
    massKv.className = "inspector-kv";
    if (instBbox) {
      appendKvRow(massKv, "Extents", formatExtents(instBbox, unit), true);
    }
    if (instMassProps) {
      appendKvRow(massKv, "Surface area", formatMassArea(instMassProps.surface_area, unit), true);
      if (instMassProps.volume_valid && typeof instMassProps.volume === "number") {
        appendKvRow(massKv, "Volume", formatMassVolume(instMassProps.volume, unit), true);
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
      }
    }
    massSection.appendChild(massKv);

    if (instMassProps && !instMassProps.volume_valid) {
      const notice = d.createElement("div");
      notice.className = "inspector-notice warn";
      const desc = d.createElement("p");
      desc.textContent = formatInvalidVolumeNotice(instMassProps.volume_invalid_reason);
      notice.appendChild(desc);
      massSection.appendChild(notice);
    }

    content.appendChild(massSection);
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
  const d = doc || (typeof document !== "undefined" ? document : createMinimalDocument());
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

  const placed = Number(counts.placed || 0);
  const identity = Number(counts.identity || 0);
  const unresolved = Number(counts.unresolved || 0);
  const undecodable = Number(counts.undecodable || 0);

  function makeChip(label, val, classes, tooltip) {
    const chip = d.createElement("div");
    chip.className = `summary-chip ${classes}`;
    chip.title = tooltip;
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

  bar.appendChild(makeChip("Total", total, "summary-total", "Total declared instances"));
  bar.appendChild(makeChip("Placed", placed, "summary-placed pill good badge-placed", "Parts placed with a 3D position"));
  bar.appendChild(makeChip("Identity", identity, "summary-identity pill neutral badge-identity", "Parts placed at the assembly origin"));
  bar.appendChild(makeChip("Unresolved", unresolved, "summary-unresolved pill warn badge-unresolved", "Part files missing from the loaded files"));
  bar.appendChild(makeChip("Undecodable", undecodable, "summary-undecodable pill bad badge-undecodable", "Parts whose position could not be read (hidden instead of placed at origin)"));

  return bar;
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
  const d = doc || (typeof document !== "undefined" ? document : createMinimalDocument());
  const unit = options.unit || DEFAULT_UNIT;
  const materialId = options.materialId || DEFAULT_MATERIAL_ID;
  const densityGcm3 =
    typeof options.densityGcm3 === "number" && Number.isFinite(options.densityGcm3)
      ? options.densityGcm3
      : DEFAULT_DENSITY_GCM3;

  const strip = d.createElement("div");
  strip.className = "assembly-mass-rollup";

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
  for (const u of ["mm", "cm", "in"]) {
    const btn = d.createElement("button");
    btn.type = "button";
    btn.className = u === unit ? "unit-btn active" : "unit-btn";
    btn.setAttribute("data-unit", u);
    btn.setAttribute("aria-pressed", u === unit ? "true" : "false");
    btn.textContent = u;
    if (typeof options.onUnitChange === "function") {
      btn.addEventListener("click", () => options.onUnitChange(u));
    }
    unitGroup.appendChild(btn);
  }
  controls.appendChild(unitGroup);

  const matSelect = d.createElement("select");
  matSelect.className = "assembly-mass-select";
  matSelect.setAttribute("aria-label", "Assembly material preset");
  for (const preset of MATERIAL_PRESETS) {
    if (preset.id === "custom") continue;
    const opt = d.createElement("option");
    opt.value = preset.id;
    opt.textContent = `${preset.label} (${preset.densityGcm3.toFixed(2)} g/cm³)`;
    if (preset.id === materialId) opt.selected = true;
    matSelect.appendChild(opt);
  }
  if (typeof options.onMaterialChange === "function") {
    matSelect.addEventListener("change", (ev) => {
      const p = getMaterialPreset(ev.target.value);
      if (p && typeof p.densityGcm3 === "number") {
        options.onMaterialChange(p.id, p.densityGcm3);
      }
    });
  }
  controls.appendChild(matSelect);
  head.appendChild(controls);
  strip.appendChild(head);

  const dl = d.createElement("dl");
  dl.className = "assembly-mass-grid";

  function addMetric(label, value, emphasis = false) {
    const row = d.createElement("div");
    row.className = emphasis ? "mass-row mass-row-total" : "mass-row";
    const dt = d.createElement("dt");
    dt.textContent = label;
    const dd = d.createElement("dd");
    dd.textContent = value;
    row.appendChild(dt);
    row.appendChild(dd);
    dl.appendChild(row);
  }

  const hasSolids = rollup && rollup.includedSolidCount > 0;
  addMetric(
    "Surface area",
    rollup && rollup.totalSurfaceArea !== null ? formatMassArea(rollup.totalSurfaceArea, unit) : "—",
  );
  addMetric(
    "Total volume",
    hasSolids ? formatMassVolume(rollup.totalVolume, unit) : "—",
  );
  addMetric(
    "World CoG",
    hasSolids && rollup.worldCentroid ? formatPoint(rollup.worldCentroid, unit) : "—",
  );
  addMetric(
    "Total mass",
    hasSolids ? formatMass(computeMassGrams(rollup.totalVolume, densityGcm3)) : "—",
    true,
  );
  strip.appendChild(dl);

  const excludedParts = [];
  if (rollup) {
    if (rollup.excludedUnresolved > 0) excludedParts.push(`${rollup.excludedUnresolved} unresolved`);
    if (rollup.excludedUndecodable > 0) excludedParts.push(`${rollup.excludedUndecodable} undecodable`);
    if (rollup.excludedOpenShell > 0) excludedParts.push(`${rollup.excludedOpenShell} open-shell`);
    if (rollup.excludedUnavailable > 0) excludedParts.push(`${rollup.excludedUnavailable} without mass data`);
  }
  if (excludedParts.length > 0) {
    const note = d.createElement("div");
    note.className = "assembly-mass-excluded";
    note.textContent = `Excluded from volume/mass: ${excludedParts.join(", ")}`;
    strip.appendChild(note);
  }

  return strip;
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
  const d = doc || (typeof document !== "undefined" ? document : createMinimalDocument());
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
    this.doc = options.document || (typeof document !== "undefined" ? document : createMinimalDocument());

    this.treeContainer = options.treeContainer || null;
    this.inspectorContainer = options.inspectorContainer || null;
    this.summaryContainer = options.summaryContainer || null;
    this.massRollupContainer = options.massRollupContainer || null;
    this.missingBannerContainer = options.missingBannerContainer || null;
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

    /** @type {Map<string, boolean>} instanceName -> isTransparent */
    this.transparencyMap = new Map();

    /** @type {Map<string, string>} instanceName -> hexColor */
    this.colorMap = new Map();

    /** @type {Map<string, { row: any, visBtn: any, isoBtn: any, selBtn: any, transBtn: any, colorBtn: any, colorSwatch: any }>} instanceName -> cached row elements */
    this.rowCache = new Map();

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

    /** @type {string} Active material preset id for assembly mass properties */
    this.massMaterialId = DEFAULT_MATERIAL_ID;

    /** @type {number} Active material density (g/cm3) for assembly mass properties */
    this.massDensityGcm3 = DEFAULT_DENSITY_GCM3;

    /** @type {Object|null} Latest computed assembly mass rollup */
    this.lastMassRollup = null;

    // Internal DOM references created during render
    this.treeListEl = null;
    this._activeGridButton = null;
    this.sliderInputEl = null;
    this.sliderValEl = null;
    this.switcherSelectEl = null;
    this.showAllBtnEl = null;
    this.hideOthersBtnEl = null;
    this.ghostOthersBtnEl = null;
    this.colorAssemblyBtnEl = null;
    this.makeAllTransparentBtnEl = null;
    this.resetAppearanceBtnEl = null;
    this.exportCsvBtnEl = null;
    this.exportJsonBtnEl = null;
    this._actionsBound = false;
    this._colorPickerEl = null;
    this._colorPickerInputEl = null;
    this._colorPickerTargetId = null;
    this._colorPickerAnchor = null;

    if (this.actionsContainer) {
      this.setupActionBar();
    }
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
    this.transparencyMap.clear();
    this.colorMap.clear();
    this.rowCache.clear();
    this.closeColorPicker(false);
    this.isolatedInstanceId = null;
    this.selectedInstanceId = null;
    this.ghostOthersActive = false;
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

      const rec = {
        ...inst,
        placement_status: status,
      };

      this.instanceMap.set(name, rec);
      const isVis = status !== STATUS_UNRESOLVED;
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
    this.summaryContainer.replaceChildren(createSummaryBarElement(counts, this.doc, options));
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
   * Computes and renders the assembly mass rollup strip across placed and
   * identity instances using GeometryPool's cached mass_properties.
   *
   * @returns {Object|null}
   */
  renderMassRollup() {
    if (this.isFlatPreview) {
      this.lastMassRollup = null;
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

    const el = createAssemblyMassRollupElement(
      rollup,
      {
        unit: this.massUnit,
        materialId: this.massMaterialId,
        densityGcm3: this.massDensityGcm3,
        onUnitChange: (nextUnit) => {
          this.massUnit = nextUnit;
          this.renderMassRollup();
          const selected = this.getSelectedInstance();
          if (selected) this.renderInspector(selected);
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
    this.massRollupContainer.hidden = false;
    this.massRollupContainer.replaceChildren(el);
    return rollup;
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

    // 1. Create root product container row, shared status descriptions, and expandable legend
    const rootEl = createRootRowElement(rootInfo, counts, this.doc, options);
    this.treeContainer.appendChild(rootEl);
    this.treeContainer.appendChild(createStatusDescriptionsElement(this.doc));
    this.treeContainer.appendChild(createStatusLegendElement(this.doc));

    // 2. Create instance <ul> grid with delegated click, focusin, and keyboard listeners
    const ul = this.doc.createElement("ul");
    ul.id = "assembly-tree";
    ul.className = "assembly-tree";
    ul.setAttribute("role", "grid");
    ul.setAttribute(
      "aria-labelledby",
      this.options.treeLabelledBy || this.options.listLabelledBy || "assembly-panel-heading"
    );
    this.treeListEl = ul;
    this._activeGridButton = null;

    const flatPreview = Boolean(rootInfo.flatPreview || counts.flatPreview || this.isFlatPreview);

    for (const inst of instances) {
      const name = inst.instance_name;
      const isVis = this.visibilityMap.get(name) !== false;
      const isIso = this.isolatedInstanceId === name;
      const isSel = this.selectedInstanceId === name;
      const isTrans = this.transparencyMap.get(name) === true;
      const colorHex = this.colorMap.get(name) || null;

      const { row: li, visBtn, isoBtn, selBtn, transBtn, colorBtn, colorSwatch } = _createTreeNodeParts(inst, {
        visible: isVis,
        isolated: isIso,
        selected: isSel,
        transparent: isTrans,
        color: colorHex,
        flatPreview: Boolean(flatPreview || options.flatPreview),
      }, this.doc);

      this.rowCache.set(name, { row: li, visBtn, isoBtn, selBtn, transBtn, colorBtn, colorSwatch });
      ul.appendChild(li);
    }

    this._bindTreeListEvents(ul);
    this.treeContainer.appendChild(ul);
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
   * Returns the ordered interactive buttons [vis, isolate, select, trans, color, browse?] for a row.
   *
   * @private
   * @param {any} row
   * @returns {any[]}
   */
  _getRowButtons(row) {
    if (!row) return [];
    return [
      row.querySelector(".inst-vis-toggle"),
      row.querySelector(".inst-isolate-btn"),
      row.querySelector(".node-select-btn"),
      row.querySelector(".inst-trans-toggle"),
      row.querySelector(".inst-color-btn"),
      row.querySelector(".inst-browse-btn"),
    ].filter(Boolean);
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

    const allRows = Array.from(this.treeListEl.querySelectorAll(".tree-node"));
    const visibleRows = [];
    let activeBtn = null;

    for (const row of allRows) {
      const visible = this._isRowVisible(row);
      if (visible) visibleRows.push(row);
      for (const btn of this._getRowButtons(row)) {
        btn.setAttribute("tabindex", "-1");
      }
    }

    const isEligible = (btn) => {
      if (!btn || btn.disabled) return false;
      const row = typeof btn.closest === "function" ? btn.closest(".tree-node") : null;
      return !!(row && visibleRows.includes(row));
    };

    if (isEligible(preferredBtn)) {
      activeBtn = preferredBtn;
    } else if (isEligible(this._activeGridButton)) {
      activeBtn = this._activeGridButton;
    } else if (visibleRows.length > 0) {
      for (const row of visibleRows) {
        const firstEnabled = this._getRowButtons(row).find((b) => !b.disabled);
        if (firstEnabled) {
          activeBtn = firstEnabled;
          break;
        }
      }
    }

    if (activeBtn) {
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
      ? ev.target.closest("button")
      : null;
    const currentRow = currentBtn && typeof currentBtn.closest === "function"
      ? currentBtn.closest(".tree-node")
      : null;
    if (!currentBtn || !currentRow) return;

    const visibleRows = Array.from(this.treeListEl.querySelectorAll(".tree-node")).filter((r) =>
      this._isRowVisible(r)
    );
    const rowIdx = visibleRows.indexOf(currentRow);
    if (rowIdx === -1) return;

    const rowButtons = this._getRowButtons(currentRow);
    const colIdx = rowButtons.indexOf(currentBtn);
    if (colIdx === -1) return;

    const pickInRow = (row, preferredCol) => {
      const btns = this._getRowButtons(row);
      if (btns[preferredCol] && !btns[preferredCol].disabled) return btns[preferredCol];
      return btns.find((b) => !b.disabled) || null;
    };

    let targetBtn = null;

    if (key === "ArrowDown") {
      if (rowIdx + 1 < visibleRows.length) {
        targetBtn = pickInRow(visibleRows[rowIdx + 1], colIdx);
      }
    } else if (key === "ArrowUp") {
      if (rowIdx - 1 >= 0) {
        targetBtn = pickInRow(visibleRows[rowIdx - 1], colIdx);
      }
    } else if (key === "ArrowRight") {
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
    } else if (key === "Home") {
      const targetRow = ev.ctrlKey ? visibleRows[0] : currentRow;
      targetBtn = this._getRowButtons(targetRow).find((b) => !b.disabled) || null;
    } else if (key === "End") {
      const targetRow = ev.ctrlKey ? visibleRows[visibleRows.length - 1] : currentRow;
      const enabled = this._getRowButtons(targetRow).filter((b) => !b.disabled);
      targetBtn = enabled.length > 0 ? enabled[enabled.length - 1] : null;
    }

    if (typeof ev.preventDefault === "function") ev.preventDefault();
    if (targetBtn) {
      this.syncRovingTabindex(targetBtn);
      if (typeof targetBtn.focus === "function") targetBtn.focus();
    }
  }

  /**
   * Binds delegated click and keyboard listeners on the instance <ul> element.
   *
   * @private
   * @param {any} ul
   */
  _bindTreeListEvents(ul) {
    const findClosestFromTarget = (rawTarget, sel) => {
      if (!rawTarget) return null;
      const target = rawTarget.nodeType === 1 ? rawTarget : rawTarget.parentElement || rawTarget.parentNode;
      if (!target) return null;
      if (typeof target.closest === "function") return target.closest(sel);
      let cur = target;
      while (cur && cur.nodeType === 1) {
        if (elementMatches(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    };

    ul.addEventListener("click", (ev) => {
      const rawTarget = ev && ev.target;
      if (!rawTarget) return;

      const visBtn = findClosestFromTarget(rawTarget, ".inst-vis-toggle");
      if (visBtn && visBtn !== ul) {
        if (visBtn.disabled) return;
        this.syncRovingTabindex(visBtn);
        const id = visBtn.getAttribute("data-instance-id");
        if (id) this.toggleInstanceVisibility(id);
        return;
      }

      const isoBtn = findClosestFromTarget(rawTarget, ".inst-isolate-btn");
      if (isoBtn && isoBtn !== ul) {
        if (isoBtn.disabled) return;
        this.syncRovingTabindex(isoBtn);
        const id = isoBtn.getAttribute("data-instance-id");
        if (id) this.isolateInstance(id);
        return;
      }

      const transBtn = findClosestFromTarget(rawTarget, ".inst-trans-toggle");
      if (transBtn && transBtn !== ul) {
        if (transBtn.disabled) return;
        this.syncRovingTabindex(transBtn);
        const id = transBtn.getAttribute("data-instance-id");
        if (id) this.toggleInstanceTransparency(id);
        return;
      }

      const colorBtn = findClosestFromTarget(rawTarget, ".inst-color-btn");
      if (colorBtn && colorBtn !== ul) {
        if (colorBtn.disabled) return;
        this.syncRovingTabindex(colorBtn);
        const id = colorBtn.getAttribute("data-instance-id");
        if (id) {
          if (this._colorPickerTargetId === id && this._colorPickerEl && !this._colorPickerEl.hidden) {
            this.closeColorPicker(false);
          } else {
            this.openColorPicker(id, colorBtn);
          }
        }
        return;
      }

      const browseBtn = findClosestFromTarget(rawTarget, ".inst-browse-btn");
      if (browseBtn && browseBtn !== ul) {
        if (!browseBtn.disabled) this.syncRovingTabindex(browseBtn);
        const id = browseBtn.getAttribute("data-instance-id") || "";
        const partNumber = browseBtn.getAttribute("data-part-number") || "";
        this.requestAddMissingFiles({ source: "tree-row", instanceId: id, partNumber });
        return;
      }

      const row = findClosestFromTarget(rawTarget, ".tree-node");
      if (row && row !== ul) {
        const id = row.getAttribute("data-instance-id");
        const cached = id ? this.rowCache.get(id) : null;
        const selBtn = (cached && cached.selBtn) || (typeof row.querySelector === "function" ? row.querySelector(".node-select-btn") : null);
        if (selBtn && !selBtn.disabled) this.syncRovingTabindex(selBtn);
        if (id) this.selectInstance(id);
      }
    });

    ul.addEventListener("keydown", (ev) => this._handleTreeKeydown(ev));
    ul.addEventListener("focusin", (ev) => {
      const btn = findClosestFromTarget(ev && ev.target, "button");
      if (btn && btn !== ul && !btn.disabled) {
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
  selectInstance(instanceId) {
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

    // Update Inspector panel
    this.renderInspector(record);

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
      this.options.onSelectInstance(record, this.getSelectedNodeElement());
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

    if (this.isFlatPreview) {
      const opts = {
        flatPreview: true,
        previewNote:
          (this.currentDocument && this.currentDocument.preview_note) || DEFAULT_FLAT_PREVIEW_NOTE,
      };
      this.inspectorContainer.replaceChildren(createInspectorElement(record, opts, this.doc));
      return;
    }

    const pn = record.part_number;
    const pool = this.scene && this.scene.geometryPool ? this.scene.geometryPool : null;
    const poolEntry =
      pn && pool && typeof pool.get === "function" ? pool.get(pn) : null;
    const baseOpts = {
      flatPreview: false,
      summary: poolEntry ? poolEntry.summary || null : null,
      massProperties: poolEntry
        ? poolEntry.massProperties || (poolEntry.summary && poolEntry.summary.mass_properties) || null
        : null,
      unit: this.massUnit,
      densityGcm3: this.massDensityGcm3,
    };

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
        this.scene &&
        this.scene.geometryPool &&
        typeof this.scene.geometryPool.has === "function" &&
        this.scene.geometryPool.has(pn) &&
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

    // Unresolved parts cannot be made visible in 3D scene
    if (record.placement_status === STATUS_UNRESOLVED) {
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
    const restoring = !instanceId || prevIsolatedId === instanceId;
    this.isolatedInstanceId = restoring ? null : instanceId;

    const hasSceneIsolate = !!(this.scene && typeof this.scene.isolateInstance === "function");
    const hasSceneSetVis = !!(this.scene && typeof this.scene.setInstanceVisibility === "function");

    // Single linear UI pass: update visibilityMap and changed cached visibility buttons without calling scene.setInstanceVisibility when scene.isolateInstance exists
    for (const [id, rec] of this.instanceMap) {
      if (rec.placement_status === STATUS_UNRESOLVED) {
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
   * Returns whether a given instance ID is placed or identity.
   *
   * @private
   * @param {string} instanceId
   * @returns {boolean}
   */
  _isInstanceSpatial(instanceId) {
    const rec = this.instanceMap.get(instanceId);
    if (!rec) return false;
    const status = normalizeStatus(rec.placement_status);
    return status === STATUS_PLACED || status === STATUS_IDENTITY;
  }

  /**
   * Returns whether the assembly contains at least one spatial instance.
   *
   * @private
   * @returns {boolean}
   */
  _hasSpatialInstances() {
    for (const rec of this.instanceMap.values()) {
      const status = normalizeStatus(rec.placement_status);
      if (status === STATUS_PLACED || status === STATUS_IDENTITY) return true;
    }
    return false;
  }

  /**
   * Returns whether all spatial instances currently have transparency enabled.
   *
   * @private
   * @returns {boolean}
   */
  _areAllSpatialTransparent() {
    if (this.scene && typeof this.scene.areAllTransparent === "function") {
      return this.scene.areAllTransparent();
    }
    let spatialCount = 0;
    for (const [id, rec] of this.instanceMap) {
      const status = normalizeStatus(rec.placement_status);
      if (status !== STATUS_PLACED && status !== STATUS_IDENTITY) continue;
      spatialCount += 1;
      if (!this.transparencyMap.get(id)) return false;
    }
    return spatialCount > 0;
  }

  /**
   * Returns whether any per-instance appearance override is active.
   *
   * @private
   * @returns {boolean}
   */
  _hasAppearanceOverrides() {
    if (this.scene && typeof this.scene.hasAppearanceOverrides === "function") {
      if (this.scene.hasAppearanceOverrides()) return true;
    }
    return this.transparencyMap.size > 0 || this.colorMap.size > 0;
  }

  /**
   * Sets up or binds the compact bulk action bar inside actionsContainer.
   * If the container already contains static buttons (e.g. localized viewer HTML),
   * binds to them in place; otherwise builds the DOM elements dynamically.
   */
  setupActionBar() {
    if (!this.actionsContainer) return;

    let showAllBtn = this.actionsContainer.querySelector("#assembly-show-all");
    let hideOthersBtn = this.actionsContainer.querySelector("#assembly-hide-others");
    let ghostOthersBtn = this.actionsContainer.querySelector("#assembly-ghost-others");
    let colorAssemblyBtn = this.actionsContainer.querySelector("#assembly-color-assembly");
    let makeAllTransparentBtn = this.actionsContainer.querySelector("#assembly-make-all-transparent");
    let resetAppearanceBtn = this.actionsContainer.querySelector("#assembly-reset-appearance");
    let exportCsvBtn = this.actionsContainer.querySelector("#assembly-export-csv");
    let exportJsonBtn = this.actionsContainer.querySelector("#assembly-export-json");

    if (
      !showAllBtn ||
      !hideOthersBtn ||
      !ghostOthersBtn ||
      !colorAssemblyBtn ||
      !makeAllTransparentBtn ||
      !resetAppearanceBtn ||
      !exportCsvBtn ||
      !exportJsonBtn
    ) {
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

      const rowAppearance = this.doc.createElement("div");
      rowAppearance.className = "assembly-actions-row assembly-actions-appearance";

      colorAssemblyBtn = this.doc.createElement("button");
      colorAssemblyBtn.type = "button";
      colorAssemblyBtn.id = "assembly-color-assembly";
      colorAssemblyBtn.className = "assembly-action-btn";
      colorAssemblyBtn.textContent = "Color Assembly";
      colorAssemblyBtn.disabled = true;
      rowAppearance.appendChild(colorAssemblyBtn);

      makeAllTransparentBtn = this.doc.createElement("button");
      makeAllTransparentBtn.type = "button";
      makeAllTransparentBtn.id = "assembly-make-all-transparent";
      makeAllTransparentBtn.className = "assembly-action-btn";
      makeAllTransparentBtn.setAttribute("aria-pressed", "false");
      makeAllTransparentBtn.textContent = "Make All Transparent";
      makeAllTransparentBtn.disabled = true;
      rowAppearance.appendChild(makeAllTransparentBtn);

      resetAppearanceBtn = this.doc.createElement("button");
      resetAppearanceBtn.type = "button";
      resetAppearanceBtn.id = "assembly-reset-appearance";
      resetAppearanceBtn.className = "assembly-action-btn";
      resetAppearanceBtn.textContent = "Reset Appearance";
      resetAppearanceBtn.disabled = true;
      rowAppearance.appendChild(resetAppearanceBtn);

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

      this.actionsContainer.replaceChildren(rowVis, rowAppearance, rowExport);
      this._actionsBound = false;
    }

    this.showAllBtnEl = showAllBtn;
    this.hideOthersBtnEl = hideOthersBtn;
    this.ghostOthersBtnEl = ghostOthersBtn;
    this.colorAssemblyBtnEl = colorAssemblyBtn;
    this.makeAllTransparentBtnEl = makeAllTransparentBtn;
    this.resetAppearanceBtnEl = resetAppearanceBtn;
    this.exportCsvBtnEl = exportCsvBtn;
    this.exportJsonBtnEl = exportJsonBtn;

    if (!this._actionsBound) {
      this._actionsBound = true;
      this.showAllBtnEl.addEventListener("click", () => this.showAll());
      this.hideOthersBtnEl.addEventListener("click", () => this.hideOthers());
      this.ghostOthersBtnEl.addEventListener("click", () => this.toggleGhostOthers());
      this.colorAssemblyBtnEl.addEventListener("click", () => this.colorAssembly());
      this.makeAllTransparentBtnEl.addEventListener("click", () => this.toggleMakeAllTransparent());
      this.resetAppearanceBtnEl.addEventListener("click", () => this.resetAppearance());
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
    const hasSpatial = this._hasSpatialInstances();
    const canActOnSelection = this._isSelectionSpatial();
    const allTransparent = this._areAllSpatialTransparent();
    const hasOverrides = this._hasAppearanceOverrides();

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
    if (this.colorAssemblyBtnEl) {
      this.colorAssemblyBtnEl.disabled = !hasSpatial;
    }
    if (this.makeAllTransparentBtnEl) {
      this.makeAllTransparentBtnEl.disabled = !hasSpatial;
      this.makeAllTransparentBtnEl.setAttribute("aria-pressed", allTransparent ? "true" : "false");
      if (allTransparent) {
        this.makeAllTransparentBtnEl.classList.add("is-active");
      } else {
        this.makeAllTransparentBtnEl.classList.remove("is-active");
      }
    }
    if (this.resetAppearanceBtnEl) {
      this.resetAppearanceBtnEl.disabled = !hasOverrides;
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
      const isUnresolved = rec.placement_status === STATUS_UNRESOLVED;
      const isVis = !isUnresolved;
      this.visibilityMap.set(id, isVis);

      const cached = this.rowCache.get(id);
      if (cached && !isUnresolved) {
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
        if (rec && rec.placement_status === STATUS_UNRESOLVED) continue;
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

  // --- Per-Instance Transparency, Color Picker & Bulk Appearance Actions -----

  /**
   * Updates a cached transparency toggle button in O(1) via class and attributes.
   *
   * @private
   * @param {any} transBtn
   * @param {boolean} isTransparent
   */
  _updateTransparencyButton(transBtn, isTransparent) {
    if (!transBtn) return;
    transBtn.classList.toggle("is-transparent", Boolean(isTransparent));
    transBtn.setAttribute("aria-pressed", isTransparent ? "true" : "false");
    transBtn.title = isTransparent ? "Make solid" : "Make transparent";
  }

  /**
   * Updates a cached color swatch button in O(1).
   *
   * @private
   * @param {any} colorBtn
   * @param {any} colorSwatch
   * @param {string|null} colorHex
   */
  _updateColorButton(colorBtn, colorSwatch, colorHex) {
    if (colorBtn) {
      colorBtn.classList.toggle("has-color", Boolean(colorHex));
      colorBtn.title = colorHex ? `Custom color (${colorHex})` : "Set custom color";
    }
    if (colorSwatch && colorSwatch.style) {
      colorSwatch.style.backgroundColor = colorHex || "";
    }
  }

  /**
   * Sets transparency for a single spatial instance, updating row UI and scene.
   *
   * @param {string} instanceId
   * @param {boolean} transparent
   * @returns {boolean}
   */
  setInstanceTransparency(instanceId, transparent) {
    if (!this._isInstanceSpatial(instanceId)) return false;
    const next = Boolean(transparent);
    if (next) {
      this.transparencyMap.set(instanceId, true);
    } else {
      this.transparencyMap.delete(instanceId);
    }

    const cached = this.rowCache.get(instanceId);
    if (cached && cached.transBtn) {
      this._updateTransparencyButton(cached.transBtn, next);
    }

    if (this.scene && typeof this.scene.setInstanceTransparency === "function") {
      this.scene.setInstanceTransparency(instanceId, next);
    }

    this._updateActionBarState();
    if (typeof this.options.onAppearanceChange === "function") {
      this.options.onAppearanceChange({ type: "transparency", instanceId, transparent: next });
    }
    this._dispatchEvent("instance-transparency-changed", { instanceId, transparent: next });
    return next;
  }

  /**
   * Toggles transparency for a single spatial instance.
   *
   * @param {string} instanceId
   * @returns {boolean}
   */
  toggleInstanceTransparency(instanceId) {
    const current = this.transparencyMap.get(instanceId) === true;
    return this.setInstanceTransparency(instanceId, !current);
  }

  /**
   * Sets or clears a custom color for a single spatial instance.
   *
   * @param {string} instanceId
   * @param {string|null} hexColor
   * @returns {string|null}
   */
  setInstanceColor(instanceId, hexColor) {
    if (!this._isInstanceSpatial(instanceId)) return null;
    const normalized = normalizeHexColor(hexColor);
    if (normalized) {
      this.colorMap.set(instanceId, normalized);
    } else {
      this.colorMap.delete(instanceId);
    }

    const cached = this.rowCache.get(instanceId);
    if (cached) {
      this._updateColorButton(cached.colorBtn, cached.colorSwatch, normalized);
    }

    if (this.scene && typeof this.scene.setInstanceColor === "function") {
      this.scene.setInstanceColor(instanceId, normalized);
    }

    this._updateActionBarState();
    if (typeof this.options.onAppearanceChange === "function") {
      this.options.onAppearanceChange({ type: "color", instanceId, color: normalized });
    }
    this._dispatchEvent("instance-color-changed", { instanceId, color: normalized });
    return normalized;
  }

  /**
   * Assigns deterministic colorblind-safe colors grouped by partNumber across
   * all spatial instances in the assembly.
   *
   * @returns {Map<string, string>}
   */
  colorAssembly() {
    let partColors = new Map();
    if (this.scene && typeof this.scene.colorAssembly === "function") {
      partColors = this.scene.colorAssembly(COLOR_ASSEMBLY_PALETTE);
    } else {
      const uniqueParts = new Set();
      for (const [id, rec] of this.instanceMap) {
        if (!this._isInstanceSpatial(id)) continue;
        uniqueParts.add(String(rec.part_number || id));
      }
      const sortedParts = Array.from(uniqueParts).sort((a, b) => a.localeCompare(b));
      for (let i = 0; i < sortedParts.length; i++) {
        partColors.set(sortedParts[i], COLOR_ASSEMBLY_PALETTE[i % COLOR_ASSEMBLY_PALETTE.length]);
      }
    }

    for (const [id, rec] of this.instanceMap) {
      if (!this._isInstanceSpatial(id)) continue;
      const key = String(rec.part_number || id);
      const assigned = partColors.get(key) || null;
      if (assigned) {
        this.colorMap.set(id, assigned);
      }
      const cached = this.rowCache.get(id);
      if (cached) {
        this._updateColorButton(cached.colorBtn, cached.colorSwatch, assigned);
      }
    }

    this.closeColorPicker(false);
    this._updateActionBarState();
    if (typeof this.options.onAppearanceChange === "function") {
      this.options.onAppearanceChange({ type: "color-assembly", partCount: partColors.size });
    }
    this._dispatchEvent("assembly-colored", { partCount: partColors.size });
    return partColors;
  }

  /**
   * Toggles transparency for all spatial instances in the assembly.
   *
   * @param {boolean} [force]
   * @returns {boolean} New all-transparent state
   */
  toggleMakeAllTransparent(force) {
    if (!this._hasSpatialInstances()) return false;
    const next = typeof force === "boolean" ? force : !this._areAllSpatialTransparent();

    for (const [id] of this.instanceMap) {
      if (!this._isInstanceSpatial(id)) continue;
      if (next) {
        this.transparencyMap.set(id, true);
      } else {
        this.transparencyMap.delete(id);
      }
      const cached = this.rowCache.get(id);
      if (cached && cached.transBtn) {
        this._updateTransparencyButton(cached.transBtn, next);
      }
    }

    if (this.scene && typeof this.scene.setAllTransparent === "function") {
      this.scene.setAllTransparent(next);
    }

    this._updateActionBarState();
    if (typeof this.options.onAppearanceChange === "function") {
      this.options.onAppearanceChange({ type: "all-transparent", transparent: next });
    }
    this._dispatchEvent("assembly-transparency-changed", { transparent: next });
    return next;
  }

  /**
   * Resets all per-instance colors and transparency overrides to defaults.
   */
  resetAppearance() {
    this.transparencyMap.clear();
    this.colorMap.clear();
    this.closeColorPicker(false);

    for (const [id, cached] of this.rowCache) {
      if (!this._isInstanceSpatial(id)) continue;
      if (cached.transBtn) this._updateTransparencyButton(cached.transBtn, false);
      this._updateColorButton(cached.colorBtn, cached.colorSwatch, null);
    }

    if (this.scene && typeof this.scene.resetAppearance === "function") {
      this.scene.resetAppearance();
    }

    this._updateActionBarState();
    if (typeof this.options.onAppearanceChange === "function") {
      this.options.onAppearanceChange({ type: "reset" });
    }
    this._dispatchEvent("assembly-appearance-reset", {});
  }

  /**
   * Lazily creates the single shared compact color picker popover for tree rows.
   *
   * @private
   * @returns {any}
   */
  _ensureColorPicker() {
    if (this._colorPickerEl) return this._colorPickerEl;

    const picker = this.doc.createElement("div");
    picker.className = "inst-color-picker";
    picker.setAttribute("role", "dialog");
    picker.setAttribute("aria-label", "Instance color picker");
    picker.hidden = true;

    const swatchesWrap = this.doc.createElement("div");
    swatchesWrap.className = "inst-color-swatches";
    for (const hex of COLOR_ASSEMBLY_PALETTE) {
      const sw = this.doc.createElement("button");
      sw.type = "button";
      sw.className = "inst-color-option";
      sw.setAttribute("data-color", hex);
      sw.setAttribute("aria-label", `Select color ${hex}`);
      sw.title = hex;
      if (sw.style) sw.style.backgroundColor = hex;
      sw.addEventListener("click", (ev) => {
        if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
        if (this._colorPickerTargetId) {
          this.setInstanceColor(this._colorPickerTargetId, hex);
        }
        this.closeColorPicker(true);
      });
      swatchesWrap.appendChild(sw);
    }
    picker.appendChild(swatchesWrap);

    const footer = this.doc.createElement("div");
    footer.className = "inst-color-picker-foot";

    const customLabel = this.doc.createElement("label");
    customLabel.className = "inst-color-custom-label";
    const colorInput = this.doc.createElement("input");
    colorInput.type = "color";
    colorInput.className = "inst-color-custom-input";
    colorInput.value = COLOR_ASSEMBLY_PALETTE[0];
    colorInput.setAttribute("aria-label", "Custom color");
    colorInput.addEventListener("input", () => {
      if (this._colorPickerTargetId) {
        this.setInstanceColor(this._colorPickerTargetId, colorInput.value);
      }
    });
    const customSpan = this.doc.createElement("span");
    customSpan.textContent = "Custom color";
    customLabel.appendChild(colorInput);
    customLabel.appendChild(customSpan);
    footer.appendChild(customLabel);

    const clearBtn = this.doc.createElement("button");
    clearBtn.type = "button";
    clearBtn.className = "inst-color-clear-btn";
    clearBtn.textContent = "Clear color";
    clearBtn.addEventListener("click", (ev) => {
      if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
      if (this._colorPickerTargetId) {
        this.setInstanceColor(this._colorPickerTargetId, null);
      }
      this.closeColorPicker(true);
    });
    footer.appendChild(clearBtn);
    picker.appendChild(footer);

    picker.addEventListener("keydown", (ev) => {
      if (ev && ev.key === "Escape") {
        if (typeof ev.preventDefault === "function") ev.preventDefault();
        if (typeof ev.stopPropagation === "function") ev.stopPropagation();
        this.closeColorPicker(true);
      }
    });

    this._colorPickerEl = picker;
    this._colorPickerInputEl = colorInput;
    if (this.treeContainer && typeof this.treeContainer.appendChild === "function") {
      this.treeContainer.appendChild(picker);
    }
    return picker;
  }

  /**
   * Opens the shared compact color picker for the specified instance.
   *
   * @param {string} instanceId
   * @param {any} [anchorEl=null]
   * @returns {any|null}
   */
  openColorPicker(instanceId, anchorEl = null) {
    if (!this._isInstanceSpatial(instanceId)) return null;
    const picker = this._ensureColorPicker();
    if (this.treeContainer && picker.parentNode !== this.treeContainer && typeof this.treeContainer.appendChild === "function") {
      this.treeContainer.appendChild(picker);
    }
    this._colorPickerTargetId = instanceId;
    this._colorPickerAnchor = anchorEl || (this.rowCache.get(instanceId)?.colorBtn || null);
    picker.setAttribute("data-instance-id", instanceId);
    picker.setAttribute("aria-label", `Set color for ${instanceId}`);

    const current = this.colorMap.get(instanceId);
    if (this._colorPickerInputEl) {
      this._colorPickerInputEl.value = current || COLOR_ASSEMBLY_PALETTE[0];
    }
    picker.hidden = false;
    return picker;
  }

  /**
   * Closes the shared compact color picker popover.
   *
   * @param {boolean} [restoreFocus=false]
   */
  closeColorPicker(restoreFocus = false) {
    const anchor = this._colorPickerAnchor;
    if (this._colorPickerEl) {
      this._colorPickerEl.hidden = true;
    }
    this._colorPickerTargetId = null;
    this._colorPickerAnchor = null;
    if (restoreFocus && anchor && typeof anchor.focus === "function") {
      anchor.focus();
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
   * Serializes `this.instanceMap` to RFC 4180 CSV and triggers a local download.
   *
   * @returns {{ filename: string, mimeType: string, content: string }}
   */
  exportBomCsv() {
    const content = serializeBomCsv(this.instanceMap, this.currentDocument);
    const base = bomFilenameBase(this.currentDocument && this.currentDocument.product_name);
    return this._triggerDownload(`${base}-bom.csv`, "text/csv;charset=utf-8", content);
  }

  /**
   * Serializes `this.instanceMap` to structured JSON and triggers a local download.
   *
   * @returns {{ filename: string, mimeType: string, content: string }}
   */
  exportBomJson() {
    const content = serializeBomJson(this.instanceMap, this.currentDocument);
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
    this.transparencyMap.clear();
    this.colorMap.clear();
    this.rowCache.clear();
    this.closeColorPicker(false);
    this._colorPickerEl = null;
    this._colorPickerInputEl = null;
    this.isolatedInstanceId = null;
    this.selectedInstanceId = null;
    this.ghostOthersActive = false;
    this.explodedScale = 0.0;

    if (this.scene && typeof this.scene.clearGhosting === "function") {
      this.scene.clearGhosting();
    }

    if (this.treeContainer) this.treeContainer.replaceChildren();
    if (this.summaryContainer) this.summaryContainer.replaceChildren();
    if (this.massRollupContainer) this.massRollupContainer.replaceChildren();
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
