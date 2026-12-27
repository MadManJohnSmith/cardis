/* Shared localization module for the CARDIS 3D viewer.
   Pure ES module, zero dependencies, keyed off document.documentElement.lang.
   Technical identifiers (error classes, CATIA version tags, container/feature
   type names, file names, pairing rules) are kept untranslated so users can
   report issues accurately. */

const STRINGS = {
  en: {
    // Status line & lifecycle
    "status.ready": "Drop a .CATPart, .CATProduct, or .zip — runs fully in your browser.",
    "status.initFailed": "the viewer failed to initialise",
    "status.failedFlatAssembly": "Failed to load flat assembly",
    "status.failedAssembly": "Failed to load assembly",
    "status.failedProduct": "Failed to load product {name}",
    "status.decodingProduct": "decoding product {name}…",
    "status.decodingAssemblyParts": "decoding {count} assembly parts…",
    "status.decodingFile": "decoding {name} ({size} B)…",
    "status.loadingS42Preview": "Loading S42 mesh preview: {completed}/{total} parts ({percent}%)…",
    "status.preparingS42": "Preparing the S42 mesh view: 0/{total} parts…",
    "status.decodingS42": "Decoding S42 mesh view: {completed}/{total} parts ({percent}%)…",
    "status.s42Loaded": "TR-1700 S42 — {decoded}/{total} unique part meshes decoded",
    "status.flatAssemblyLoaded": "{title} — {count} decoded parts",
    "status.decodeFailed": "{name}: decode failed",
    "status.emptyMeshReason": "{check}: {vertices} vertices decoded, {triangles} triangles",
    "status.emptyMeshDetail": "{reason} — the export carries no drawable surface",
    "status.carriersLoaded": "{name} — {label} (decoded carriers, not a surface render)",
    "status.partLoaded": "{name} — {vertices} vertices, {triangles} triangles",
    "status.assemblyAllUnresolved.one": "{name} — {count} unresolved instance: a .CATProduct contains no 3D mesh; drop the folder, a .zip, or select the .CATProduct together with its .CATPart files.",
    "status.assemblyAllUnresolved.many": "{name} — {count} unresolved instances: a .CATProduct contains no 3D mesh; drop the folder, a .zip, or select the .CATProduct together with its .CATPart files.",
    "status.assemblyLoaded.one": "{name} — {total} instance ({placed} placed, {identity} identity, {unresolved} unresolved, {undecodable} undecodable)",
    "status.assemblyLoaded.many": "{name} — {total} instances ({placed} placed, {identity} identity, {unresolved} unresolved, {undecodable} undecodable)",
    "status.sampleFetchFailed": "sample fetch failed: {status}",
    "status.webglUnavailable": "This browser cannot draw 3D: WebGL is turned off or not available.",
    "status.webglNext": "Turn on hardware acceleration in the browser's settings, or open this page in another browser.",

    // Next-step hints by error class
    "nextStep.notCatia": "This does not look like a CATIA V5 file. Check that it is a .CATPart or .CATProduct saved by CATIA V5, not V4 or 3DEXPERIENCE.",
    "nextStep.truncated": "The file seems to be cut short. Download or copy it again, then drop it here once more.",
    "nextStep.missingFile": "A file the assembly needs is missing. Drop the .CATProduct together with all its .CATPart files, or a .zip of the whole folder.",
    "nextStep.noSurface": "The file holds no surface this reader can draw yet. Its details in the panels still apply. If you expected a shape, report it with the file's CATIA version.",
    "nextStep.unsupportedSurface": "This kind of surface is not decoded yet. You can report it; the file itself is not needed.",
    "nextStep.brokenMesh": "The mesh came out broken. You can report it with the error name above.",
    "nextStep.viewerInit": "Your browser could not start the decoder. Try an up-to-date Chrome, Firefox, Edge or Safari.",
    "nextStep.flatAssembly": "The submarine preview could not load. Reload the page; if it keeps failing, drop a file of your own instead.",
    "nextStep.default": "You can report it on GitHub with the error name above; the file itself is not needed.",

    // Controls, readouts & tools
    "curves.one": "{count} loop",
    "curves.many": "{count} loops",
    "size.readout": "size {dims} (file units, most likely mm)",
    "search.count": "{shown} of {total}",
    "fullscreen.enter": "Full screen",
    "fullscreen.exit": "Exit full screen",
    "measure.firstPoint": "Measure: tap a first point on the model",
    "measure.secondPoint": "Measure: now tap a second point",
    "measure.missed": "Measure: that tap missed the model, try again",
    "measure.distance": "distance {dist} (dx × dy × dz {parts}) (file units, most likely mm)",
    "measure.explodedNote": "; the exploded view moves parts apart, so set it to 0 to measure between parts",
    "share.localOnly": "Links work for the sample parts and the submarine. Your own files stay on your device, so they have no link.",
    "share.copied": "Link copied. It opens this part with this angle and cut.",

    // Sanity gate & quality badges
    "gate.status.pass": "pass",
    "gate.status.fail": "fail",
    "gate.mirror": "the §3.4 gate — the _score_export mirror",
    "gate.failedCheck": "failed check",
    "gate.vertices": "vertices",
    "gate.triangles": "triangles",
    "gate.degenerate": "degenerate",
    "gate.max": "(max {max})",
    "gate.boundingBox": "bounding box",
    "gate.warnings": "warnings",
    "gate.noExport": "no export — the decode failed (see the classified error)",
    "quality.partial": "Partial mesh · {count} records declined",
    "quality.dupPin": "Inferred welds (dup-pin) · {count} loops",
    "quality.inferredGrid": "Inferred grid connectivity · {count} grids",
    "quality.untrimmedBspline": "Untrimmed B-spline surfaces · {count}",
    "quality.note": "the sanity gate passes on any non-empty manifold mesh — this export is not complete",

    // Bodies panel
    "bodies.measuring": "measuring visual components…",
    "bodies.visible": "visible",
    "bodies.hidden": "hidden",
    "bodies.component": "Component {n}",
    "bodies.triangles": "{count} tri",
    "bodies.showAll": "Show all",

    // Feature / Spec Tree panel
    "feature.kind": "feature-tree-only",
    "feature.noGeometry": "no-geometry",
    "feature.none": "no framed feature name",
    "feature.note": "{count} framed feature-name record(s), byte order — a name census of the parametric records, never a surface and never counted as geometry.",
    "feature.detail": "{type}: {count} framed record(s) — first at byte {offset} (0x{hex}). A name census location, never geometry.",

    // Metadata panel
    "meta.schema": "schema",
    "meta.documentName": "document name",
    "meta.detectedVersion": "detected version",
    "meta.kind": "kind",
    "meta.fileSize": "file size",
    "meta.magic": "magic",
    "meta.trailer": "trailer",
    "meta.containers": "containers ({count})",
    "meta.colName": "name",
    "meta.colParent": "parent",
    "meta.colIdx": "idx",
    "meta.inspectFailed": "inspect failed",

    // Assembly UI badges, tooltips, tree & inspector
    "badge.placed.label": "Placed",
    "badge.placed.tooltip": "Instance placed at spatial 3D transform",
    "badge.identity.label": "Identity",
    "badge.identity.tooltip": "Default identity placement at origin",
    "badge.unresolved.label": "Unresolved Part",
    "badge.unresolved.tooltip": "Part missing from catalog — not rendered in 3D scene (never omitted from tree)",
    "badge.undecodable.label": "Undecodable Placement",
    "badge.undecodable.tooltip": "Transform unresolvable — anti-masking: never falls back to identity origin",

    "assembly.root": "Assembly Root",
    "assembly.unknownInstance": "Unknown Instance",
    "assembly.product": "Product",
    "assembly.explode": "Explode",
    "assembly.selectRootAria": "Select root assembly product",
    "assembly.instances.one": "{count} instance",
    "assembly.instances.many": "{count} instances",
    "assembly.breakdown": "({placed} placed, {identity} identity, {unresolved} unresolved, {undecodable} undecodable)",

    "assembly.summary.total": "Total",
    "assembly.summary.totalTitle": "Total declared instances",
    "assembly.summary.placed": "Placed",
    "assembly.summary.placedTitle": "Instances placed with 3D transform",
    "assembly.summary.identity": "Identity",
    "assembly.summary.identityTitle": "Instances with identity origin placement",
    "assembly.summary.unresolved": "Unresolved",
    "assembly.summary.unresolvedTitle": "Component parts missing from catalog (never omitted)",
    "assembly.summary.undecodable": "Undecodable",
    "assembly.summary.undecodableTitle": "Undecodable placements (anti-masking enforced)",

    "assembly.vis.missing": "Part missing from catalog",
    "assembly.vis.hide": "Hide instance",
    "assembly.vis.show": "Show instance",
    "assembly.vis.aria": "Toggle visibility for {name}",
    "assembly.iso.isolate": "Isolate instance",
    "assembly.iso.restore": "Restore all instances",
    "assembly.iso.aria": "Isolate {name}",

    "assembly.inspector.empty": "Select an instance to view transform and pairing details.",
    "assembly.inspector.partNumber": "Part Number",
    "assembly.inspector.pairingRule": "Pairing Rule",
    "assembly.inspector.classification": "Classification",
    "assembly.inspector.objectTag": "Object Tag",
    "assembly.inspector.transform": "Coordinate Transform",
    "assembly.inspector.translation": "Translation (mm)",
    "assembly.inspector.quaternion": "Quaternion (w-first)",
    "assembly.inspector.identityTableAria": "Identity coordinates table",
    "assembly.inspector.spatialTableAria": "Spatial coordinates table",

    "assembly.notice.undecodableTitle": "Undecodable Placement",
    "assembly.notice.undecodableBody": "Transform unresolvable from binary records. Anti-masking invariant strictly enforced: this instance is never defaulted to origin identity.",
    "assembly.notice.unresolvedTitle": "Unresolved Part",
    "assembly.notice.unresolvedBody": "Component .CATPart file missing from uploaded catalog. The instance is classified and visible in the tree, but 3D geometry is not available.",
    "assembly.notice.identityTitle": "Origin Identity Default",
    "assembly.notice.identityBody": "No _Position transform declared in CATProduct pool. Placed at canonical identity origin.",
  },

  es: {
    // Status line & lifecycle
    "status.ready": "Suelta un .CATPart, .CATProduct o .zip: todo se procesa en tu navegador.",
    "status.initFailed": "el visor no pudo iniciar",
    "status.failedFlatAssembly": "No se pudo cargar el ensamble plano",
    "status.failedAssembly": "No se pudo cargar el ensamble",
    "status.failedProduct": "No se pudo cargar el producto {name}",
    "status.decodingProduct": "decodificando el producto {name}…",
    "status.decodingAssemblyParts": "decodificando {count} piezas del ensamble…",
    "status.decodingFile": "decodificando {name} ({size} B)…",
    "status.loadingS42Preview": "Cargando la vista previa del S42: {completed}/{total} piezas ({percent}%)…",
    "status.preparingS42": "Preparando la vista del S42: 0/{total} piezas…",
    "status.decodingS42": "Decodificando la vista del S42: {completed}/{total} piezas ({percent}%)…",
    "status.s42Loaded": "TR-1700 S42 — {decoded}/{total} mallas de piezas únicas decodificadas",
    "status.flatAssemblyLoaded": "{title} — {count} piezas decodificadas",
    "status.decodeFailed": "{name}: no se pudo decodificar",
    "status.emptyMeshReason": "{check}: {vertices} vértices decodificados, {triangles} triángulos",
    "status.emptyMeshDetail": "{reason} — la exportación no trae ninguna superficie que dibujar",
    "status.carriersLoaded": "{name} — {label} (portadores decodificados, no una superficie renderizada)",
    "status.partLoaded": "{name} — {vertices} vértices, {triangles} triángulos",
    "status.assemblyAllUnresolved.one": "{name} — {count} instancia sin resolver: un .CATProduct no contiene mallas 3D; suelta la carpeta, un .zip o elige el .CATProduct junto con sus archivos .CATPart.",
    "status.assemblyAllUnresolved.many": "{name} — {count} instancias sin resolver: un .CATProduct no contiene mallas 3D; suelta la carpeta, un .zip o elige el .CATProduct junto con sus archivos .CATPart.",
    "status.assemblyLoaded.one": "{name} — {total} instancia ({placed} colocadas, {identity} en origen, {unresolved} sin resolver, {undecodable} sin decodificar)",
    "status.assemblyLoaded.many": "{name} — {total} instancias ({placed} colocadas, {identity} en origen, {unresolved} sin resolver, {undecodable} sin decodificar)",
    "status.sampleFetchFailed": "no se pudo cargar el ejemplo: {status}",
    "status.webglUnavailable": "Este navegador no puede dibujar en 3D: WebGL está desactivado o no está disponible.",
    "status.webglNext": "Activa la aceleración por hardware en la configuración del navegador o abre esta página en otro navegador.",

    // Next-step hints by error class
    "nextStep.notCatia": "No parece un archivo CATIA V5. Revisa que sea un .CATPart o .CATProduct guardado con CATIA V5, no con V4 ni 3DEXPERIENCE.",
    "nextStep.truncated": "El archivo parece estar incompleto. Descárgalo o cópialo de nuevo y vuelve a soltarlo aquí.",
    "nextStep.missingFile": "Falta un archivo que el ensamble necesita. Suelta el .CATProduct junto con todos sus .CATPart, o un .zip con la carpeta completa.",
    "nextStep.noSurface": "El archivo no trae ninguna superficie que este lector sepa dibujar todavía. Sus detalles en los paneles siguen siendo válidos. Si esperabas ver una forma, puedes reportarlo con la versión de CATIA del archivo.",
    "nextStep.unsupportedSurface": "Este tipo de superficie todavía no se decodifica. Puedes reportarlo; no hace falta compartir el archivo.",
    "nextStep.brokenMesh": "La malla salió dañada. Puedes reportarlo con el nombre del error de arriba.",
    "nextStep.viewerInit": "Tu navegador no pudo iniciar el decodificador. Prueba con una versión reciente de Chrome, Firefox, Edge o Safari.",
    "nextStep.flatAssembly": "La vista previa del submarino no cargó. Recarga la página; si sigue fallando, suelta un archivo tuyo.",
    "nextStep.default": "Puedes reportarlo en GitHub con el nombre del error de arriba; no hace falta compartir el archivo.",

    // Controls, readouts & tools
    "curves.one": "{count} lazo",
    "curves.many": "{count} lazos",
    "size.readout": "tamaño {dims} (unidades del archivo, probablemente mm)",
    "search.count": "{shown} de {total}",
    "fullscreen.enter": "Pantalla completa",
    "fullscreen.exit": "Salir de pantalla completa",
    "measure.firstPoint": "Medir: toca un primer punto del modelo",
    "measure.secondPoint": "Medir: ahora toca un segundo punto",
    "measure.missed": "Medir: ese toque no cayó en el modelo, inténtalo otra vez",
    "measure.distance": "distancia {dist} (dx × dy × dz {parts}) (unidades del archivo, probablemente mm)",
    "measure.explodedNote": "; la vista explosionada separa las piezas, ponla en 0 para medir entre piezas",
    "share.localOnly": "Los enlaces funcionan con las piezas de ejemplo y el submarino. Tus propios archivos se quedan en tu equipo, así que no tienen enlace.",
    "share.copied": "Enlace copiado. Abre esta pieza con este ángulo y este corte.",

    // Sanity gate & quality badges
    "gate.status.pass": "aprobada",
    "gate.status.fail": "fallida",
    "gate.mirror": "comprobación de calidad de la malla en el navegador",
    "gate.failedCheck": "prueba fallida",
    "gate.vertices": "vértices",
    "gate.triangles": "triángulos",
    "gate.degenerate": "degenerados",
    "gate.max": "(máx. {max})",
    "gate.boundingBox": "caja envolvente",
    "gate.warnings": "advertencias",
    "gate.noExport": "sin exportación: la decodificación falló (revisa el error clasificado)",
    "quality.partial": "Malla parcial · {count} registros omitidos",
    "quality.dupPin": "Uniones deducidas (dup-pin) · {count} lazos",
    "quality.inferredGrid": "Conectividad de rejilla deducida · {count} rejillas",
    "quality.untrimmedBspline": "Superficies B-spline sin recortar · {count}",
    "quality.note": "la revisión aprueba cualquier malla múltiple no vacía; esta exportación no está completa",

    // Bodies panel
    "bodies.measuring": "calculando componentes visuales…",
    "bodies.visible": "visible",
    "bodies.hidden": "oculto",
    "bodies.component": "Componente {n}",
    "bodies.triangles": "{count} tri",
    "bodies.showAll": "Mostrar todos",

    // Feature / Spec Tree panel
    "feature.kind": "solo árbol de operaciones",
    "feature.noGeometry": "sin geometría",
    "feature.none": "sin nombres de operación",
    "feature.note": "{count} registro(s) de nombre de operación en orden de bytes: conteo de registros paramétricos, nunca una superficie ni geometría.",
    "feature.detail": "{type}: {count} registro(s) — primero en el byte {offset} (0x{hex}). Ubicación en el conteo de nombres, nunca geometría.",

    // Metadata panel
    "meta.schema": "esquema",
    "meta.documentName": "nombre del documento",
    "meta.detectedVersion": "versión detectada",
    "meta.kind": "tipo",
    "meta.fileSize": "tamaño de archivo",
    "meta.magic": "firma",
    "meta.trailer": "cierre",
    "meta.containers": "contenedores ({count})",
    "meta.colName": "nombre",
    "meta.colParent": "padre",
    "meta.colIdx": "índice",
    "meta.inspectFailed": "inspección fallida",

    // Assembly UI badges, tooltips, tree & inspector
    "badge.placed.label": "Colocada",
    "badge.placed.tooltip": "Instancia colocada con transformación 3D espacial",
    "badge.identity.label": "En origen",
    "badge.identity.tooltip": "Posición identidad predeterminada en el origen",
    "badge.unresolved.label": "Pieza sin resolver",
    "badge.unresolved.tooltip": "Pieza ausente en el catálogo: no se dibuja en 3D (nunca se omite del árbol)",
    "badge.undecodable.label": "Posición sin decodificar",
    "badge.undecodable.tooltip": "Transformación no resoluble: nunca se sustituye por el origen",

    "assembly.root": "Raíz del ensamble",
    "assembly.unknownInstance": "Instancia desconocida",
    "assembly.product": "Producto",
    "assembly.explode": "Separar",
    "assembly.selectRootAria": "Seleccionar producto raíz del ensamble",
    "assembly.instances.one": "{count} instancia",
    "assembly.instances.many": "{count} instancias",
    "assembly.breakdown": "({placed} colocadas, {identity} en origen, {unresolved} sin resolver, {undecodable} sin decodificar)",

    "assembly.summary.total": "Total",
    "assembly.summary.totalTitle": "Instancias declaradas",
    "assembly.summary.placed": "Colocadas",
    "assembly.summary.placedTitle": "Instancias colocadas con transformación 3D",
    "assembly.summary.identity": "En origen",
    "assembly.summary.identityTitle": "Instancias en el origen",
    "assembly.summary.unresolved": "Sin resolver",
    "assembly.summary.unresolvedTitle": "Piezas ausentes en el catálogo (nunca se omiten)",
    "assembly.summary.undecodable": "Sin decodificar",
    "assembly.summary.undecodableTitle": "Posiciones sin decodificar (nunca se inventan)",

    "assembly.vis.missing": "Pieza que falta en el catálogo",
    "assembly.vis.hide": "Ocultar instancia",
    "assembly.vis.show": "Mostrar instancia",
    "assembly.vis.aria": "Alternar visibilidad de {name}",
    "assembly.iso.isolate": "Aislar instancia",
    "assembly.iso.restore": "Mostrar todas las instancias",
    "assembly.iso.aria": "Aislar {name}",

    "assembly.inspector.empty": "Elige una instancia para ver su transformación y sus uniones.",
    "assembly.inspector.partNumber": "Número de pieza",
    "assembly.inspector.pairingRule": "Regla de unión",
    "assembly.inspector.classification": "Clasificación",
    "assembly.inspector.objectTag": "Etiqueta de objeto",
    "assembly.inspector.transform": "Transformación de coordenadas",
    "assembly.inspector.translation": "Traslación (mm)",
    "assembly.inspector.quaternion": "Cuaternión (w primero)",
    "assembly.inspector.identityTableAria": "Tabla de coordenadas en el origen",
    "assembly.inspector.spatialTableAria": "Tabla de coordenadas espaciales",

    "assembly.notice.undecodableTitle": "Posición sin decodificar",
    "assembly.notice.undecodableBody": "No se pudo resolver la transformación desde los registros binarios. Por seguridad, esta instancia nunca se coloca en el origen por defecto.",
    "assembly.notice.unresolvedTitle": "Pieza sin resolver",
    "assembly.notice.unresolvedBody": "Falta el archivo .CATPart en el catálogo cargado. La instancia sigue visible en el árbol, pero su geometría 3D no está disponible.",
    "assembly.notice.identityTitle": "Posición identidad en el origen",
    "assembly.notice.identityBody": "No se declaró ninguna transformación _Position en el archivo CATProduct. Se coloca en el origen.",
  },
};

/**
 * Returns the active language code ("es" or "en") from document.documentElement.lang.
 *
 * @param {Document|any} [doc]
 * @returns {"en"|"es"}
 */
export function getLang(doc) {
  const d = doc || (typeof document !== "undefined" ? document : null);
  const raw = d && d.documentElement && d.documentElement.lang ? String(d.documentElement.lang) : "en";
  return raw.toLowerCase().startsWith("es") ? "es" : "en";
}

/**
 * Returns the BCP 47 locale tag for number formatting.
 *
 * @param {Document|any} [doc]
 * @returns {string}
 */
export function getLocale(doc) {
  const d = doc || (typeof document !== "undefined" ? document : null);
  const raw = d && d.documentElement && d.documentElement.lang ? String(d.documentElement.lang) : "";
  if (!raw) return "en-US";
  if (raw.toLowerCase() === "en") return "en-US";
  return raw;
}

/**
 * Translates a message key for the active document language with `{param}` substitution.
 *
 * @param {string} key
 * @param {Record<string, any>} [params]
 * @param {Document|any} [doc]
 * @returns {string}
 */
export function t(key, params = null, doc = null) {
  const lang = getLang(doc);
  const table = STRINGS[lang] || STRINGS.en;
  let msg = table[key] !== undefined ? table[key] : STRINGS.en[key];
  if (msg === undefined) return key;
  if (params) {
    msg = msg.replace(/\{([a-zA-Z0-9_]+)\}/g, (_, name) =>
      params[name] !== undefined && params[name] !== null ? String(params[name]) : `{${name}}`,
    );
  }
  return msg;
}

/**
 * Formats a numeric value using the document language locale.
 *
 * @param {number} value
 * @param {Intl.NumberFormatOptions} [options]
 * @param {Document|any} [doc]
 * @returns {string}
 */
export function formatNumber(value, options = undefined, doc = null) {
  return Number(value).toLocaleString(getLocale(doc), options);
}
