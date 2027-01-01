/* Shared zero-dependency localization helper for dynamic viewer strings.
   Provides direct keyed lookup via t(key, params), locale detection via
   isSpanish(), and WCAG 2.2 Technique H58 lang="en" helpers for raw English
   decoder diagnostics on Spanish pages (<html lang="es">).
*/

export const CATALOG = Object.freeze({
  en: Object.freeze({
    // Bodies panel (#bodies-list)
    "bodies.measuring": "measuring visual components…",
    "bodies.show": "Show",
    "bodies.showComponentAria": "Show Component {n}",
    "bodies.visible": "visible",
    "bodies.hidden": "hidden",
    "bodies.component": "Component {n}",
    "bodies.triCount": "{formatted} tri",
    "bodies.showAll": "Show all",

    // Compact drop prompt (#drop-compact-prompt)
    "dropCompact.missingParts": Object.freeze({
      one: "{count} missing {token} file — drop it here or click to add to this assembly",
      other: "{count} missing {token} files — drop them here or click to add to this assembly",
    }),

    // Assembly tree inline missing-part browse button (.inst-browse-btn)
    "assembly.browse": "Browse",
    "assembly.browseMissingPartAria": "Browse for missing part {part}",
    "assembly.browseMissingPartTitle": "Browse for missing .CATPart file",

    // Scene loader progress count
    "sceneLoader.partsCount": "{done} / {total} parts",

    // Shared technical details disclosure summary
    "tech.details": "Technical details",

    // Gate panel (#gate)
    "gate.status": "Status",
    "gate.ready": "Ready",
    "gate.checkFailed": "Check failed",
    "gate.issue": "Issue",
    "gate.vertices": "Vertices",
    "gate.triangles": "Triangles",
    "gate.size": "Size",
    "gate.warnings": "warnings",
    "gate.specMirror": "Gate: spec §3.4 ({fn} mirror)",
    "gate.gateStatus": "gate status",
    "gate.failedCheck": "failed check",
    "gate.degenerate": "degenerate",
    "gate.maxDegenerate": "(max {max})",
    "gate.boundingBox": "bounding box",

    // Feature tree & detail panels (#feature-tree, #feature-detail)
    "feature.noGeometry": "No 3D geometry",
    "feature.noneFound": "No named features found",
    "feature.recordCountNote": "{count} parametric feature record(s) listed by name (not 3D geometry).",
    "feature.mode": "mode",
    "feature.framedRecordNote": "{count} framed feature-name record(s), byte order — a name census of the parametric records.",
    "feature.detailSummary": "{type}: {count} feature record(s) in this part (name list only, not 3D geometry).",
    "feature.firstOffset": "first offset",
    "feature.announceSelection": "{type}: {count} feature record(s) in this part — first at byte {offset} ({hexOffset}).",

    // Document metadata panel (#meta)
    "meta.document": "Document",
    "meta.catiaVersion": "CATIA version",
    "meta.fileType": "File type",
    "meta.kindPart": "Part",
    "meta.kindAssembly": "Assembly",
    "meta.fileSize": "File size",
    "meta.schema": "schema",
    "meta.kind": "kind",
    "meta.sizeBytes": "size (bytes)",
    "meta.magic": "magic",
    "meta.trailer": "trailer",
    "meta.containers": "containers ({count})",
    "meta.containerCaption": "Container metadata",
    "meta.colName": "name",
    "meta.colParent": "parent",
    "meta.colIdx": "idx",
    "meta.inspectFailed": "inspect failed",

    // Mass properties panel (#mass-panel)
    "mass.invalidDensity": "Enter a positive density greater than 0 g/cm³ to calculate mass.",
  }),

  es: Object.freeze({
    // Bodies panel (#bodies-list)
    "bodies.measuring": "midiendo componentes visuales…",
    "bodies.show": "Mostrar",
    "bodies.showComponentAria": "Mostrar componente {n}",
    "bodies.visible": "visible",
    "bodies.hidden": "oculto",
    "bodies.component": "Componente {n}",
    "bodies.triCount": "{formatted} triáng.",
    "bodies.showAll": "Mostrar todo",

    // Compact drop prompt (#drop-compact-prompt)
    "dropCompact.missingParts": Object.freeze({
      one: "Falta {count} archivo {token} — suéltalo aquí o haz clic para agregarlo a este ensamble",
      other: "Faltan {count} archivos {token} — suéltalos aquí o haz clic para agregarlos a este ensamble",
    }),

    // Assembly tree inline missing-part browse button (.inst-browse-btn)
    "assembly.browse": "Buscar",
    "assembly.browseMissingPartAria": "Buscar la pieza faltante {part}",
    "assembly.browseMissingPartTitle": "Buscar archivo .CATPart faltante",

    // Scene loader progress count
    "sceneLoader.partsCount": "{done} / {total} piezas",

    // Shared technical details disclosure summary
    "tech.details": "Detalles técnicos",

    // Gate panel (#gate)
    "gate.status": "Estado",
    "gate.ready": "Lista",
    "gate.checkFailed": "Revisión fallida",
    "gate.issue": "Problema",
    "gate.vertices": "Vértices",
    "gate.triangles": "Triángulos",
    "gate.size": "Tamaño",
    "gate.warnings": "advertencias",
    "gate.specMirror": "Criterio: spec §3.4 (espejo de {fn})",
    "gate.gateStatus": "estado de la revisión",
    "gate.failedCheck": "prueba fallida",
    "gate.degenerate": "degenerados",
    "gate.maxDegenerate": "(máx. {max})",
    "gate.boundingBox": "caja envolvente",

    // Feature tree & detail panels (#feature-tree, #feature-detail)
    "feature.noGeometry": "Sin geometría 3D",
    "feature.noneFound": "No se encontraron operaciones con nombre",
    "feature.recordCountNote": "{count} registro(s) de operaciones paramétricas listados por nombre (no geometría 3D).",
    "feature.mode": "modo",
    "feature.framedRecordNote": "{count} registro(s) de nombres de operaciones, en orden de bytes: un censo de nombres de los registros paramétricos.",
    "feature.detailSummary": "{type}: {count} registro(s) de operación en esta pieza (solo lista de nombres, no geometría 3D).",
    "feature.firstOffset": "primer desplazamiento",
    "feature.announceSelection": "{type}: {count} registro(s) de operación en esta pieza — primero en el byte {offset} ({hexOffset}).",

    // Document metadata panel (#meta)
    "meta.document": "Documento",
    "meta.catiaVersion": "Versión de CATIA",
    "meta.fileType": "Tipo de archivo",
    "meta.kindPart": "Pieza",
    "meta.kindAssembly": "Ensamble",
    "meta.fileSize": "Tamaño del archivo",
    "meta.schema": "esquema",
    "meta.kind": "tipo",
    "meta.sizeBytes": "tamaño (bytes)",
    "meta.magic": "firma",
    "meta.trailer": "tráiler",
    "meta.containers": "contenedores ({count})",
    "meta.containerCaption": "Metadatos del contenedor",
    "meta.colName": "nombre",
    "meta.colParent": "padre",
    "meta.colIdx": "índ.",
    "meta.inspectFailed": "error de inspección",

    // Mass properties panel (#mass-panel)
    "mass.invalidDensity": "Introduce una densidad positiva mayor que 0 g/cm³ para calcular la masa.",
  }),
});

/**
 * Returns the active viewer locale ("es" or "en") for the given document
 * (or the global document if omitted). Defaults to "en" when unavailable.
 *
 * @param {Document|Object|null} [doc]
 * @returns {"en"|"es"}
 */
export function getLocale(doc) {
  const target = doc !== undefined ? doc : (typeof document !== "undefined" ? document : null);
  const raw =
    target && target.documentElement && typeof target.documentElement.lang === "string"
      ? target.documentElement.lang.trim().toLowerCase()
      : "";
  return raw === "es" || raw.startsWith("es-") ? "es" : "en";
}

/**
 * Returns true when the active document declares Spanish (<html lang="es">).
 *
 * @param {Document|Object|null} [doc]
 * @returns {boolean}
 */
export function isSpanish(doc) {
  return getLocale(doc) === "es";
}

function resolveLocaleOption(options) {
  if (options && typeof options.lang === "string" && options.lang.trim()) {
    const norm = options.lang.trim().toLowerCase();
    return norm === "es" || norm.startsWith("es-") ? "es" : "en";
  }
  if (options && options.doc !== undefined) {
    return getLocale(options.doc);
  }
  return getLocale();
}

/**
 * Looks up a localized string by key with safe single-pass parameter
 * interpolation and singular/plural selection on `params.count`.
 * Falls back to English when a key is missing from the active locale,
 * and to `key` itself if unknown.
 *
 * @param {string} key
 * @param {Record<string, unknown>} [params]
 * @param {{ lang?: string, doc?: Document|Object|null }} [options]
 * @returns {string}
 */
export function t(key, params = {}, options = {}) {
  const locale = resolveLocaleOption(options);
  const table = CATALOG[locale] || CATALOG.en;
  let entry = Object.prototype.hasOwnProperty.call(table, key)
    ? table[key]
    : Object.prototype.hasOwnProperty.call(CATALOG.en, key)
    ? CATALOG.en[key]
    : null;

  if (entry === null) return String(key);

  if (typeof entry === "function") {
    return String(entry(params || {}));
  }

  if (typeof entry === "object" && entry !== null) {
    const n = params && params.count !== undefined ? Number(params.count) : NaN;
    entry = n === 1 && typeof entry.one === "string" ? entry.one : entry.other;
    if (typeof entry !== "string") return String(key);
  }

  return entry.replace(/\{(\w+)\}/g, (match, name) => {
    if (
      params &&
      Object.prototype.hasOwnProperty.call(params, name) &&
      params[name] !== undefined &&
      params[name] !== null
    ) {
      return String(params[name]);
    }
    return match;
  });
}

/**
 * Returns ` lang="en"` for HTML templates carrying raw English decoder output
 * on Spanish pages (WCAG 2.2 Technique H58), or `""` on English pages.
 *
 * @param {Document|Object|null} [doc]
 * @returns {string}
 */
export function enLangAttr(doc) {
  return isSpanish(doc) ? ' lang="en"' : "";
}

/**
 * Applies or clears `lang="en"` on a DOM element holding raw English decoder
 * output when rendering on a Spanish page (WCAG 2.2 Technique H58).
 *
 * @param {Element|Object|null} el
 * @param {unknown} text
 * @param {Document|Object|null} [doc]
 */
export function setEnglishLang(el, text, doc) {
  if (!el) return;
  const hasText = text !== undefined && text !== null && String(text).trim().length > 0;
  if (isSpanish(doc) && hasText) {
    if (typeof el.setAttribute === "function") el.setAttribute("lang", "en");
  } else if (typeof el.removeAttribute === "function") {
    el.removeAttribute("lang");
  }
}
