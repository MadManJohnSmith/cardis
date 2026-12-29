/* Shared localization module for the CARDIS 3D viewer.
   Pure ES module, zero dependencies, keyed off document.documentElement.lang.
   Technical identifiers (error classes, CATIA version tags, container/feature
   type names, file names, pairing rules) are kept untranslated so users can
   report issues accurately. */

const STRINGS = {
  en: {
    // Shared UI
    "common.technicalDetails": "Technical details",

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
    "status.carriersLoaded": "{name} — {label} (points and curves only, no 3D surface)",
    "status.partLoaded": "{name} — {vertices} vertices, {triangles} triangles",
    "status.assemblyAllUnresolved.one": "{name} — {count} unresolved instance: a .CATProduct contains no 3D mesh; drop the folder, a .zip, or select the .CATProduct together with its .CATPart files.",
    "status.assemblyAllUnresolved.many": "{name} — {count} unresolved instances: a .CATProduct contains no 3D mesh; drop the folder, a .zip, or select the .CATProduct together with its .CATPart files.",
    "status.assemblyLoaded.one": "{name} — {total} instance ({placed} placed, {identity} identity, {unresolved} unresolved, {undecodable} undecodable)",
    "status.assemblyLoaded.many": "{name} — {total} instances ({placed} placed, {identity} identity, {unresolved} unresolved, {undecodable} undecodable)",
    "status.sampleFetchFailed": "sample fetch failed: {status}",
    "status.webglUnavailable": "This browser cannot draw 3D: WebGL is turned off or not available.",
    "status.webglNext": "Turn on hardware acceleration in the browser's settings, or open this page in another browser.",
    "handoff.expired": "The file dropped on the home page expired before it could open. Drop the file here again.",
    "handoff.blocked": "Browser storage blocked passing the file from the home page. Drop the file here directly.",
    "handoff.empty": "No pending file was found from the home page. Drop the file here again.",

    // Next-step hints by error class
    "nextStep.notCatia": "This does not look like a CATIA V5 file. Check that it is a .CATPart or .CATProduct saved by CATIA V5, not V4 or 3DEXPERIENCE.",
    "nextStep.truncated": "The file seems to be cut short. Download or copy it again, then drop it here once more.",
    "nextStep.missingFile": "A file the assembly needs is missing. Drop the .CATProduct together with all its .CATPart files, or a .zip of the whole folder.",
    "nextStep.zipLimitExceeded": "This ZIP archive is larger than the browser safety limit. Unzip it on your computer, then drop the .CATProduct and .CATPart files or folder here directly.",
    "nextStep.noSurface": "The file holds no surface this reader can draw yet. Its details in the panels still apply. If you expected a shape, report it with the file's CATIA version.",
    "nextStep.unsupportedSurface": "This kind of surface is not decoded yet. You can report it; the file itself is not needed.",
    "nextStep.brokenMesh": "The mesh came out broken. You can report it with the error name above.",
    "nextStep.viewerInit": "Your browser could not start the decoder. Try an up-to-date Chrome, Firefox, Edge or Safari.",
    "nextStep.flatAssembly": "The submarine preview could not load. Reload the page; if it keeps failing, drop a file of your own instead.",
    "nextStep.invalidUrlScheme": "Only https:// URLs are allowed for remote models (or http://localhost and http://127.0.0.1 for local development).",
    "nextStep.remoteHttpError": "Check that the URL is spelled correctly and publicly reachable without authentication.",
    "nextStep.remoteSizeLimit": "The remote download exceeded the browser safety limit (128 MiB per file, 512 MiB total). Download the files locally and open them directly instead.",
    "nextStep.remoteCorsError": "The hosting server blocked cross-origin browser requests (CORS). Configure the server to send Access-Control-Allow-Origin, or download the file locally and drop it here.",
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
    "url.enterHttps": "Please enter at least one HTTPS URL.",

    // Sanity gate & quality badges
    "gate.status": "Status",
    "gate.status.pass": "Ready",
    "gate.status.fail": "Check failed",
    "gate.issue": "Issue",
    "gate.size": "Size",
    "gate.gateStatus": "gate status",
    "gate.failedCheck": "failed check",
    "gate.vertices": "Vertices",
    "gate.triangles": "Triangles",
    "gate.degenerate": "degenerate",
    "gate.max": "(max {max})",
    "gate.boundingBox": "bounding box",
    "gate.warnings": "warnings",
    "gate.noExport": "No mesh available — the file could not be decoded.",
    "quality.partial": "Partial mesh · {count} skipped",
    "quality.partialTitle": "Some geometry records could not be decoded cleanly and were skipped.",
    "quality.dupPin": "Estimated seams · {count} loops",
    "quality.dupPinTitle": "Some face boundaries were joined automatically because explicit seam links were not decoded.",
    "quality.inferredGrid": "Estimated surface grids · {count} grids",
    "quality.inferredGridTitle": "Surface connectivity was reconstructed from an ordered grid of points.",
    "quality.untrimmedBspline": "Untrimmed curved surfaces · {count}",
    "quality.untrimmedBsplineTitle": "Curved surfaces are shown without trim boundaries.",
    "quality.note": "Mesh is viewable, but some surfaces were skipped or estimated.",

    // Bodies panel
    "bodies.measuring": "measuring visual components…",
    "bodies.visible": "visible",
    "bodies.hidden": "hidden",
    "bodies.component": "Component {n}",
    "bodies.triangles": "{count} tri",
    "bodies.showAll": "Show all",

    // Feature / Spec Tree panel
    "feature.mode": "mode",
    "feature.noGeometry": "No 3D geometry",
    "feature.none": "No named features found",
    "feature.note": "{count} parametric feature record(s) listed by name (not 3D geometry).",
    "feature.detail": "{type}: {count} feature record(s) in this part (name list only, not 3D geometry).",
    "feature.firstOffset": "first offset",
    "feature.byteOffset": "byte {offset} ({hex})",
    "feature.announce": "{type}: {count} feature record(s) in this part — first at byte {offset} ({hex}).",

    // Metadata panel
    "meta.schema": "schema",
    "meta.documentName": "Document",
    "meta.detectedVersion": "CATIA version",
    "meta.fileType": "File type",
    "meta.kind": "kind",
    "meta.fileSize": "File size",
    "meta.sizeBytes": "size (bytes)",
    "meta.magic": "magic",
    "meta.trailer": "trailer",
    "meta.containers": "containers ({count})",
    "meta.colName": "name",
    "meta.colParent": "parent",
    "meta.colIdx": "idx",
    "meta.inspectFailed": "inspect failed",

    // Assembly UI badges, tooltips, tree & inspector
    "badge.placed.label": "Placed",
    "badge.placed.tooltip": "Placed at its 3D position in the assembly",
    "badge.identity.label": "At origin",
    "badge.identity.tooltip": "Placed at the assembly origin (0, 0, 0)",
    "badge.unresolved.label": "Missing part",
    "badge.unresolved.tooltip": "Part file not found — listed in the tree but not shown in 3D",
    "badge.undecodable.label": "Placement unavailable",
    "badge.undecodable.tooltip": "Position could not be read — hidden instead of placed at the origin",

    "assembly.root": "Assembly Root",
    "assembly.statusLegend": "Status legend",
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
    "assembly.summary.placedTitle": "Parts placed with a 3D position",
    "assembly.summary.identity": "Identity",
    "assembly.summary.identityTitle": "Parts placed at the assembly origin",
    "assembly.summary.unresolved": "Unresolved",
    "assembly.summary.unresolvedTitle": "Part files missing from the loaded files",
    "assembly.summary.undecodable": "Undecodable",
    "assembly.summary.undecodableTitle": "Parts whose position could not be read (hidden instead of placed at origin)",

    "assembly.vis.missing": "Part missing from catalog",
    "assembly.vis.hide": "Hide instance",
    "assembly.vis.show": "Show instance",
    "assembly.vis.aria": "Toggle visibility for {name}",
    "assembly.iso.isolate": "Isolate instance",
    "assembly.iso.restore": "Restore all instances",
    "assembly.iso.aria": "Isolate {name}",

    "assembly.inspector.empty": "Select a part in the tree to view its position and orientation.",
    "assembly.inspector.partNumber": "Part Number",
    "assembly.inspector.placement": "Placement",
    "assembly.inspector.pairingRule": "Pairing Rule",
    "assembly.inspector.classification": "Classification",
    "assembly.inspector.objectTag": "Object Tag",
    "assembly.inspector.transform": "Position & orientation",
    "assembly.inspector.translation": "Translation (mm)",
    "assembly.inspector.rotation": "Rotation (deg)",
    "assembly.inspector.quaternion": "Quaternion (w-first)",
    "assembly.inspector.identityTableAria": "Identity coordinates table",
    "assembly.inspector.spatialTableAria": "Spatial coordinates table",

    "assembly.notice.undecodableTitle": "Placement unavailable",
    "assembly.notice.undecodableBody": "The position of this part could not be read from the file. It is hidden from the 3D view rather than placed at the origin.",
    "assembly.notice.unresolvedTitle": "Missing part file",
    "assembly.notice.unresolvedBody": "The .CATPart file for this component was not included. It remains listed in the assembly tree, but its 3D shape is not available.",
    "assembly.notice.identityTitle": "Placed at origin",
    "assembly.notice.identityBody": "No separate position was stored for this part, so it is placed at the assembly origin (0, 0, 0).",
  },

  es: {
    // Shared UI
    "common.technicalDetails": "Detalles técnicos",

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
    "status.carriersLoaded": "{name} — {label} (solo puntos y curvas, sin superficie 3D)",
    "status.partLoaded": "{name} — {vertices} vértices, {triangles} triángulos",
    "status.assemblyAllUnresolved.one": "{name} — {count} instancia sin resolver: un .CATProduct no contiene mallas 3D; suelta la carpeta, un .zip o elige el .CATProduct junto con sus archivos .CATPart.",
    "status.assemblyAllUnresolved.many": "{name} — {count} instancias sin resolver: un .CATProduct no contiene mallas 3D; suelta la carpeta, un .zip o elige el .CATProduct junto con sus archivos .CATPart.",
    "status.assemblyLoaded.one": "{name} — {total} instancia ({placed} colocadas, {identity} en origen, {unresolved} sin resolver, {undecodable} sin decodificar)",
    "status.assemblyLoaded.many": "{name} — {total} instancias ({placed} colocadas, {identity} en origen, {unresolved} sin resolver, {undecodable} sin decodificar)",
    "status.sampleFetchFailed": "no se pudo cargar el ejemplo: {status}",
    "status.webglUnavailable": "Este navegador no puede dibujar en 3D: WebGL está desactivado o no está disponible.",
    "status.webglNext": "Activa la aceleración por hardware en la configuración del navegador o abre esta página en otro navegador.",
    "handoff.expired": "El archivo soltado en la página de inicio caducó antes de abrirse. Vuelve a soltarlo aquí.",
    "handoff.blocked": "El almacenamiento del navegador impidió pasar el archivo desde la página de inicio. Suéltalo aquí directamente.",
    "handoff.empty": "No se encontró ningún archivo pendiente desde la página de inicio. Vuelve a soltarlo aquí.",

    // Next-step hints by error class
    "nextStep.notCatia": "No parece un archivo CATIA V5. Revisa que sea un .CATPart o .CATProduct guardado con CATIA V5, no con V4 ni 3DEXPERIENCE.",
    "nextStep.truncated": "El archivo parece estar incompleto. Descárgalo o cópialo de nuevo y vuelve a soltarlo aquí.",
    "nextStep.missingFile": "Falta un archivo que el ensamble necesita. Suelta el .CATProduct junto con todos sus .CATPart, o un .zip con la carpeta completa.",
    "nextStep.zipLimitExceeded": "Este archivo ZIP supera el límite de seguridad del navegador. Descomprímelo en tu computadora y suelta aquí directamente el .CATProduct y sus .CATPart o la carpeta.",
    "nextStep.noSurface": "El archivo no trae ninguna superficie que este lector sepa dibujar todavía. Sus detalles en los paneles siguen siendo válidos. Si esperabas ver una forma, puedes reportarlo con la versión de CATIA del archivo.",
    "nextStep.unsupportedSurface": "Este tipo de superficie todavía no se decodifica. Puedes reportarlo; no hace falta compartir el archivo.",
    "nextStep.brokenMesh": "La malla salió dañada. Puedes reportarlo con el nombre del error de arriba.",
    "nextStep.viewerInit": "Tu navegador no pudo iniciar el decodificador. Prueba con una versión reciente de Chrome, Firefox, Edge o Safari.",
    "nextStep.flatAssembly": "La vista previa del submarino no cargó. Recarga la página; si sigue fallando, suelta un archivo tuyo.",
    "nextStep.invalidUrlScheme": "Solo se permiten URLs https:// para modelos remotos (o http://localhost y http://127.0.0.1 para desarrollo local).",
    "nextStep.remoteHttpError": "Verifica que la URL esté bien escrita y sea accesible públicamente sin autenticación.",
    "nextStep.remoteSizeLimit": "La descarga remota superó el límite de seguridad del navegador (128 MiB por archivo, 512 MiB en total). Descarga los archivos localmente y ábrelos directamente.",
    "nextStep.remoteCorsError": "El servidor bloqueó las peticiones entre orígenes del navegador (CORS). Configura Access-Control-Allow-Origin o descarga el archivo localmente y suéltalo aquí.",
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
    "url.enterHttps": "Escribe al menos una URL HTTPS.",

    // Sanity gate & quality badges
    "gate.status": "Estado",
    "gate.status.pass": "Lista",
    "gate.status.fail": "Revisión fallida",
    "gate.issue": "Problema",
    "gate.size": "Tamaño",
    "gate.gateStatus": "estado de revisión",
    "gate.failedCheck": "prueba fallida",
    "gate.vertices": "Vértices",
    "gate.triangles": "Triángulos",
    "gate.degenerate": "degenerados",
    "gate.max": "(máx. {max})",
    "gate.boundingBox": "caja envolvente",
    "gate.warnings": "advertencias",
    "gate.noExport": "Sin malla disponible: no se pudo decodificar el archivo.",
    "quality.partial": "Malla parcial · {count} omitidos",
    "quality.partialTitle": "Algunos registros de geometría no se pudieron decodificar con limpieza y se omitieron.",
    "quality.dupPin": "Uniones estimadas · {count} lazos",
    "quality.dupPinTitle": "Algunos bordes de cara se unieron automáticamente porque no se decodificaron enlaces explícitos.",
    "quality.inferredGrid": "Rejillas de superficie estimadas · {count} rejillas",
    "quality.inferredGridTitle": "La conectividad de la superficie se reconstruyó a partir de una rejilla ordenada de puntos.",
    "quality.untrimmedBspline": "Superficies curvas sin recortar · {count}",
    "quality.untrimmedBsplineTitle": "Las superficies curvas se muestran sin sus bordes de recorte.",
    "quality.note": "La malla se puede inspeccionar, pero algunas superficies se omitieron o estimaron.",

    // Bodies panel
    "bodies.measuring": "calculando componentes visuales…",
    "bodies.visible": "visible",
    "bodies.hidden": "oculto",
    "bodies.component": "Componente {n}",
    "bodies.triangles": "{count} tri",
    "bodies.showAll": "Mostrar todos",

    // Feature / Spec Tree panel
    "feature.mode": "modo",
    "feature.noGeometry": "Sin geometría 3D",
    "feature.none": "No se encontraron operaciones con nombre",
    "feature.note": "{count} registro(s) de operación paramétrica listados por nombre (no geometría 3D).",
    "feature.detail": "{type}: {count} registro(s) de operación en esta pieza (solo lista de nombres, no geometría 3D).",
    "feature.firstOffset": "primer desplazamiento",
    "feature.byteOffset": "byte {offset} ({hex})",
    "feature.announce": "{type}: {count} registro(s) de operación en esta pieza — primero en el byte {offset} ({hex}).",

    // Metadata panel
    "meta.schema": "esquema",
    "meta.documentName": "Documento",
    "meta.detectedVersion": "Versión de CATIA",
    "meta.fileType": "Tipo de archivo",
    "meta.kind": "tipo",
    "meta.fileSize": "Tamaño de archivo",
    "meta.sizeBytes": "tamaño (bytes)",
    "meta.magic": "firma",
    "meta.trailer": "cierre",
    "meta.containers": "contenedores ({count})",
    "meta.colName": "nombre",
    "meta.colParent": "padre",
    "meta.colIdx": "índice",
    "meta.inspectFailed": "inspección fallida",

    // Assembly UI badges, tooltips, tree & inspector
    "badge.placed.label": "Colocada",
    "badge.placed.tooltip": "Colocada en su posición 3D dentro del ensamble",
    "badge.identity.label": "En origen",
    "badge.identity.tooltip": "Colocada en el origen del ensamble (0, 0, 0)",
    "badge.unresolved.label": "Pieza faltante",
    "badge.unresolved.tooltip": "No se encontró el archivo de la pieza: aparece en el árbol pero no en 3D",
    "badge.undecodable.label": "Posición no disponible",
    "badge.undecodable.tooltip": "No se pudo leer la posición: se oculta en lugar de colocarla en el origen",

    "assembly.root": "Raíz del ensamble",
    "assembly.statusLegend": "Leyenda de estados",
    "assembly.unknownInstance": "Instancia desconocida",
    "assembly.product": "Producto",
    "assembly.explode": "Separar",
    "assembly.selectRootAria": "Seleccionar producto raíz del ensamble",
    "assembly.instances.one": "{count} instancia",
    "assembly.instances.many": "{count} instancias",
    "assembly.breakdown": "({placed} colocadas, {identity} en origen, {unresolved} sin resolver, {undecodable} sin decodificar)",

    "assembly.summary.total": "Total",
    "assembly.summary.totalTitle": "Total de instancias declaradas",
    "assembly.summary.placed": "Colocadas",
    "assembly.summary.placedTitle": "Piezas colocadas con posición 3D",
    "assembly.summary.identity": "En origen",
    "assembly.summary.identityTitle": "Piezas colocadas en el origen del ensamble",
    "assembly.summary.unresolved": "Faltantes",
    "assembly.summary.unresolvedTitle": "Archivos de pieza faltantes entre los archivos cargados",
    "assembly.summary.undecodable": "Sin posición",
    "assembly.summary.undecodableTitle": "Piezas cuya posición no se pudo leer (ocultas en vez de colocarlas en el origen)",

    "assembly.vis.missing": "Pieza que falta en el catálogo",
    "assembly.vis.hide": "Ocultar instancia",
    "assembly.vis.show": "Mostrar instancia",
    "assembly.vis.aria": "Alternar visibilidad de {name}",
    "assembly.iso.isolate": "Aislar instancia",
    "assembly.iso.restore": "Mostrar todas las instancias",
    "assembly.iso.aria": "Aislar {name}",

    "assembly.inspector.empty": "Elige una pieza del árbol para ver su posición y orientación.",
    "assembly.inspector.partNumber": "Número de pieza",
    "assembly.inspector.placement": "Colocación",
    "assembly.inspector.pairingRule": "Regla de unión",
    "assembly.inspector.classification": "Clasificación",
    "assembly.inspector.objectTag": "Etiqueta de objeto",
    "assembly.inspector.transform": "Posición y orientación",
    "assembly.inspector.translation": "Traslación (mm)",
    "assembly.inspector.rotation": "Rotación (grados)",
    "assembly.inspector.quaternion": "Cuaternión (w primero)",
    "assembly.inspector.identityTableAria": "Tabla de coordenadas en el origen",
    "assembly.inspector.spatialTableAria": "Tabla de coordenadas espaciales",

    "assembly.notice.undecodableTitle": "Posición no disponible",
    "assembly.notice.undecodableBody": "No se pudo leer la posición de esta pieza en el archivo. Se oculta de la vista 3D en lugar de colocarla en el origen.",
    "assembly.notice.unresolvedTitle": "Falta el archivo de la pieza",
    "assembly.notice.unresolvedBody": "No se incluyó el archivo .CATPart de este componente. Sigue listado en el árbol del ensamble, pero su forma 3D no está disponible.",
    "assembly.notice.identityTitle": "Colocada en el origen",
    "assembly.notice.identityBody": "No se guardó una posición separada para esta pieza, así que se coloca en el origen del ensamble (0, 0, 0).",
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
