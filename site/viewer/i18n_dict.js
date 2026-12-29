/* Keyed i18n dictionary for the CARDIS 3D viewer (en / es).
   Pure ES module with zero external dependencies — works in both the browser
   and Node unit tests. Technical identifiers (check names, error classes,
   CATPrtCont, file extensions, record types, file names) remain untranslated. */

export const DICTIONARY = {
  en: {
    "drop.compact": "Load another <strong>.CATPart</strong>, <strong>.CATProduct</strong>, or <strong>.zip</strong> — click or drop here.",
    "drop.aria": "Choose or drop CATIA V5 files",

    "status.ready": "Drop a .CATPart, .CATProduct, or .zip — runs fully in your browser.",
    "status.init_failed": "the viewer failed to initialise",
    "status.flat_failed": "Failed to load flat assembly",
    "status.assembly_failed": "Failed to load assembly",
    "status.product_failed": "Failed to load product {name}",
    "status.decoding_product": "decoding product {name}…",
    "status.decoding_assembly_parts": "decoding {count} assembly parts…",
    "status.decoding_file": "decoding {name} ({size} B)…",
    "status.decode_failed": "{name}: decode failed",
    "status.empty_mesh_reason": "{check}: {vertices} vertices decoded, {triangles} triangles",
    "status.empty_mesh_detail": "{reason} — the export carries no drawable surface",
    "status.no_surface_display": "{name} — {label} (points and curves only, no 3D surface)",
    "status.part_loaded": "{name} — {vertices} vertices, {triangles} triangles",
    "status.s42_preview_progress": "Loading S42 mesh preview: {completed}/{total} parts ({percent}%)…",
    "status.s42_prepare": "Preparing the S42 mesh view: 0/{total} parts…",
    "status.s42_decoding": "Decoding S42 mesh view: {completed}/{total} parts ({percent}%)…",
    "status.s42_loaded": "TR-1700 S42 — {decoded}/{total} unique part meshes decoded",
    "status.flat_loaded": "{title} — {count} decoded parts",
    "status.assembly_all_unresolved": "{name} — {count} unresolved {instances}: a .CATProduct contains no 3D mesh; drop the folder, a .zip, or select the .CATProduct together with its .CATPart files.",
    "status.assembly_loaded": "{name} — {count} {instances} ({placed} placed, {identity} identity, {unresolved} unresolved, {undecodable} undecodable)",
    "status.sample_failed": "sample fetch failed: {status}",
    "status.webgl_unavailable": "This browser cannot draw 3D: WebGL is turned off or not available.",

    "word.instance_one": "instance",
    "word.instance_other": "instances",
    "word.loop_one": "{count} loop",
    "word.loop_other": "{count} loops",
    "word.of": "{shown} of {total}",

    "controls.size_readout": "size {dims} (file units, most likely mm)",
    "controls.fullscreen": "Full screen",
    "controls.exit_fullscreen": "Exit full screen",

    "bodies.measuring": "measuring visual components…",
    "bodies.visible": "visible",
    "bodies.hidden": "hidden",
    "bodies.component": "Component {index}",
    "bodies.tri": "{count} tri",
    "bodies.show_all": "Show all",

    "gate.pass": "Ready",
    "gate.fail": "Check failed",
    "gate.status": "Status",
    "gate.failed_check": "Issue",
    "gate.vertices": "Vertices",
    "gate.triangles": "Triangles",
    "gate.degenerate": "degenerate",
    "gate.max": "(max {max})",
    "gate.bounding_box": "Size",
    "gate.warnings": "warnings",
    "gate.tech_details": "Technical details",
    "gate.no_export": "No mesh available — the file could not be decoded.",

    "quality.partial": "Partial mesh · {count} skipped",
    "quality.dup_pin": "Estimated seams · {count} loops",
    "quality.inferred_grid": "Estimated surface grids · {count} grids",
    "quality.untrimmed_bspline": "Untrimmed curved surfaces · {count}",
    "quality.note": "Mesh is viewable, but some surfaces were skipped or estimated.",

    "feature.no_geometry": "No 3D geometry",
    "feature.none": "No named features found",
    "feature.note": "{count} parametric feature record(s) listed by name (not 3D geometry).",
    "feature.detail": "{type}: {count} feature record(s) in this part (name list only, not 3D geometry).",

    "meta.document_name": "Document",
    "meta.detected_version": "CATIA version",
    "meta.kind": "File type",
    "meta.file_size": "File size",
    "meta.kind_part": "Part",
    "meta.kind_assembly": "Assembly",
    "meta.tech_details": "Technical details",
    "meta.schema": "schema",
    "meta.magic": "magic",
    "meta.trailer": "trailer",
    "meta.containers": "containers ({count})",
    "meta.col_name": "name",
    "meta.col_parent": "parent",
    "meta.col_idx": "idx",
    "meta.inspect_failed": "inspect failed",

    "error.next.not_catia": "This does not look like a CATIA V5 file. Check that it is a .CATPart or .CATProduct saved by CATIA V5, not V4 or 3DEXPERIENCE.",
    "error.next.truncated": "The file seems to be cut short. Download or copy it again, then drop it here once more.",
    "error.next.missing_file": "A file the assembly needs is missing. Drop the .CATProduct together with all its .CATPart files, or a .zip of the whole folder.",
    "error.next.zip_limit": "This ZIP archive is larger than the browser safety limit. Unzip it on your computer, then drop the .CATProduct and .CATPart files or folder here directly.",
    "error.next.no_surface": "The file holds no surface this reader can draw yet. Its details in the panels still apply. If you expected a shape, report it with the file's CATIA version.",
    "error.next.unsupported_surface": "This kind of surface is not decoded yet. You can report it; the file itself is not needed.",
    "error.next.broken_mesh": "The mesh came out broken. You can report it with the error name above.",
    "error.next.viewer_init": "Your browser could not start the decoder. Try an up-to-date Chrome, Firefox, Edge or Safari.",
    "error.next.flat_assembly": "The submarine preview could not load. Reload the page; if it keeps failing, drop a file of your own instead.",
    "error.next.default": "You can report it on GitHub with the error name above; the file itself is not needed.",
    "error.next.webgl": "Turn on hardware acceleration in the browser's settings, or open this page in another browser.",

    "measure.first": "Measure: tap a first point on the model",
    "measure.second": "Measure: now tap a second point",
    "measure.missed": "Measure: that tap missed the model, try again",
    "measure.distance": "distance {dist} (dx × dy × dz {parts}) (file units, most likely mm)",
    "measure.exploded_suffix": "; the exploded view moves parts apart, so set it to 0 to measure between parts",

    "share.local_only": "Links work for the sample parts and the submarine. Your own files stay on your device, so they have no link.",
    "share.copied": "Link copied. It opens this part with this angle and cut.",

    "assembly.badge.placed.label": "Placed",
    "assembly.badge.placed.tooltip": "Placed at its 3D position in the assembly",
    "assembly.badge.identity.label": "At origin",
    "assembly.badge.identity.tooltip": "Placed at the assembly origin (0, 0, 0)",
    "assembly.badge.unresolved.label": "Missing part",
    "assembly.badge.unresolved.tooltip": "Part file not found — listed in the tree but not shown in 3D",
    "assembly.badge.undecodable.label": "Placement unavailable",
    "assembly.badge.undecodable.tooltip": "Position could not be read — hidden instead of placed at the origin",

    "assembly.status_legend": "Status legend",

    "assembly.summary.total.label": "Total",
    "assembly.summary.total.tooltip": "Total declared instances",
    "assembly.summary.placed.label": "Placed",
    "assembly.summary.placed.tooltip": "Parts placed with a 3D position",
    "assembly.summary.identity.label": "Identity",
    "assembly.summary.identity.tooltip": "Parts placed at the assembly origin",
    "assembly.summary.unresolved.label": "Unresolved",
    "assembly.summary.unresolved.tooltip": "Part files missing from the loaded files",
    "assembly.summary.undecodable.label": "Undecodable",
    "assembly.summary.undecodable.tooltip": "Parts whose position could not be read (hidden instead of placed at origin)",

    "assembly.root_default": "Assembly Root",
    "assembly.breakdown": "({placed} placed, {identity} identity, {unresolved} unresolved, {undecodable} undecodable)",

    "assembly.node.missing": "Part missing from catalog",
    "assembly.node.hide": "Hide instance",
    "assembly.node.show": "Show instance",
    "assembly.node.restore_all": "Restore all instances",
    "assembly.node.isolate": "Isolate instance",
    "assembly.node.aria_toggle_vis": "Toggle visibility for {name}",
    "assembly.node.aria_isolate": "Isolate {name}",

    "assembly.inspector.empty": "Select a part in the tree to view its position and orientation.",
    "assembly.inspector.unknown": "Unknown Instance",
    "assembly.inspector.part_number": "Part Number",
    "assembly.inspector.placement": "Placement",
    "assembly.inspector.geometry": "Geometry",
    "assembly.inspector.computing_geometry": "Computing geometric properties…",
    "assembly.inspector.vertices": "Vertices",
    "assembly.inspector.triangles": "Triangles",
    "assembly.inspector.dimensions": "Dimensions (X × Y × Z)",
    "assembly.inspector.surface_area": "Surface area",
    "assembly.inspector.enclosed_volume": "Enclosed volume",
    "assembly.inspector.geometry_note": "Computed in browser from decoded mesh (file units, most likely mm).",
    "assembly.inspector.position_orientation": "Position & orientation",
    "assembly.inspector.tech_details": "Technical details",
    "assembly.inspector.pairing_rule": "Pairing Rule",
    "assembly.inspector.classification": "Classification",
    "assembly.inspector.object_tag": "Object Tag",

    "assembly.notice.undecodable.title": "Placement unavailable",
    "assembly.notice.undecodable.body": "The position of this part could not be read from the file. It is hidden from the 3D view rather than placed at the origin.",
    "assembly.notice.unresolved.title": "Missing part file",
    "assembly.notice.unresolved.body": "The .CATPart file for this component was not included. It remains listed in the assembly tree, but its 3D shape is not available.",
    "assembly.notice.identity.title": "Placed at origin",
    "assembly.notice.identity.body": "No separate position was stored for this part, so it is placed at the assembly origin (0, 0, 0).",

    "assembly.transform.aria_identity": "Identity coordinates table",
    "assembly.transform.aria_spatial": "Spatial coordinates table",
    "assembly.transform.aria_quaternion": "Quaternion orientation table",
    "assembly.transform.translation": "Translation (mm)",
    "assembly.transform.rotation": "Rotation (deg)",
    "assembly.transform.quaternion": "Quaternion (w-first)",

    "assembly.explode": "Explode",
    "assembly.switcher.aria": "Select root assembly product",
    "assembly.search.placeholder": "Find a part by name",
  },

  es: {
    "drop.compact": "Cargar otro <strong>.CATPart</strong>, <strong>.CATProduct</strong> o <strong>.zip</strong>: haz clic o suelta aquí.",
    "drop.aria": "Elige o suelta archivos CATIA V5",

    "status.ready": "Suelta un .CATPart, .CATProduct o .zip: todo se procesa en tu navegador.",
    "status.init_failed": "el visor no pudo iniciar",
    "status.flat_failed": "No se pudo cargar el ensamble plano",
    "status.assembly_failed": "No se pudo cargar el ensamble",
    "status.product_failed": "No se pudo cargar el producto {name}",
    "status.decoding_product": "decodificando el producto {name}…",
    "status.decoding_assembly_parts": "decodificando {count} piezas del ensamble…",
    "status.decoding_file": "decodificando {name} ({size} B)…",
    "status.decode_failed": "{name}: no se pudo decodificar",
    "status.empty_mesh_reason": "{check}: {vertices} vértices decodificados, {triangles} triángulos",
    "status.empty_mesh_detail": "{reason} — la exportación no trae ninguna superficie que dibujar",
    "status.no_surface_display": "{name} — {label} (solo puntos y curvas, sin superficie 3D)",
    "status.part_loaded": "{name} — {vertices} vértices, {triangles} triángulos",
    "status.s42_preview_progress": "Cargando la vista previa del S42: {completed}/{total} piezas ({percent}%)…",
    "status.s42_prepare": "Preparando la vista del S42: 0/{total} piezas…",
    "status.s42_decoding": "Decodificando la vista del S42: {completed}/{total} piezas ({percent}%)…",
    "status.s42_loaded": "TR-1700 S42 — {decoded}/{total} mallas de piezas únicas decodificadas",
    "status.flat_loaded": "{title} — {count} piezas decodificadas",
    "status.assembly_all_unresolved": "{name} — {count} {instances} sin resolver: un .CATProduct no contiene malla 3D; suelta la carpeta, un .zip o selecciona el .CATProduct junto con sus archivos .CATPart.",
    "status.assembly_loaded": "{name} — {count} {instances} ({placed} colocadas, {identity} identidad, {unresolved} sin resolver, {undecodable} sin decodificar)",
    "status.sample_failed": "no se pudo cargar el ejemplo: {status}",
    "status.webgl_unavailable": "Este navegador no puede dibujar en 3D: WebGL está desactivado o no está disponible.",

    "word.instance_one": "instancia",
    "word.instance_other": "instancias",
    "word.loop_one": "{count} lazo",
    "word.loop_other": "{count} lazos",
    "word.of": "{shown} de {total}",

    "controls.size_readout": "tamaño {dims} (unidades del archivo, probablemente mm)",
    "controls.fullscreen": "Pantalla completa",
    "controls.exit_fullscreen": "Salir de pantalla completa",

    "bodies.measuring": "calculando componentes visuales…",
    "bodies.visible": "visible",
    "bodies.hidden": "oculto",
    "bodies.component": "Componente {index}",
    "bodies.tri": "{count} tri",
    "bodies.show_all": "Mostrar todos",

    "gate.pass": "Lista",
    "gate.fail": "Revisión fallida",
    "gate.status": "Estado",
    "gate.failed_check": "Problema",
    "gate.vertices": "Vértices",
    "gate.triangles": "Triángulos",
    "gate.degenerate": "degenerados",
    "gate.max": "(máx. {max})",
    "gate.bounding_box": "Tamaño",
    "gate.warnings": "advertencias",
    "gate.tech_details": "Detalles técnicos",
    "gate.no_export": "Sin malla disponible: no se pudo decodificar el archivo.",

    "quality.partial": "Malla parcial · {count} omitidos",
    "quality.dup_pin": "Uniones estimadas · {count} lazos",
    "quality.inferred_grid": "Rejillas estimadas · {count} rejillas",
    "quality.untrimmed_bspline": "Superficies curvas sin recortar · {count}",
    "quality.note": "La malla se puede ver, pero algunas superficies se omitieron o se estimaron.",

    "feature.no_geometry": "Sin geometría 3D",
    "feature.none": "No se encontraron operaciones con nombre",
    "feature.note": "{count} registro(s) de operaciones paramétricas listados por nombre (no geometría 3D).",
    "feature.detail": "{type}: {count} registro(s) de operación en esta pieza (solo lista de nombres, no geometría 3D).",

    "meta.document_name": "Documento",
    "meta.detected_version": "Versión de CATIA",
    "meta.kind": "Tipo de archivo",
    "meta.file_size": "Tamaño del archivo",
    "meta.kind_part": "Pieza",
    "meta.kind_assembly": "Ensamble",
    "meta.tech_details": "Detalles técnicos",
    "meta.schema": "esquema",
    "meta.magic": "firma",
    "meta.trailer": "cola",
    "meta.containers": "contenedores ({count})",
    "meta.col_name": "nombre",
    "meta.col_parent": "padre",
    "meta.col_idx": "índ.",
    "meta.inspect_failed": "falló la inspección",

    "error.next.not_catia": "No parece un archivo CATIA V5. Revisa que sea un .CATPart o .CATProduct guardado con CATIA V5, no con V4 ni 3DEXPERIENCE.",
    "error.next.truncated": "El archivo parece estar incompleto. Descárgalo o cópialo de nuevo y vuelve a soltarlo aquí.",
    "error.next.missing_file": "Falta un archivo que el ensamble necesita. Suelta el .CATProduct junto con todos sus .CATPart, o un .zip con la carpeta completa.",
    "error.next.zip_limit": "Este archivo ZIP supera el límite de seguridad del navegador. Descomprímelo en tu computadora y suelta aquí directamente la carpeta o los archivos .CATProduct y .CATPart.",
    "error.next.no_surface": "El archivo no trae ninguna superficie que este lector sepa dibujar todavía. Sus detalles en los paneles siguen siendo válidos. Si esperabas ver una forma, puedes reportarlo con la versión de CATIA del archivo.",
    "error.next.unsupported_surface": "Este tipo de superficie todavía no se decodifica. Puedes reportarlo; no hace falta compartir el archivo.",
    "error.next.broken_mesh": "La malla salió dañada. Puedes reportarlo con el nombre del error de arriba.",
    "error.next.viewer_init": "Tu navegador no pudo iniciar el decodificador. Prueba con una versión reciente de Chrome, Firefox, Edge o Safari.",
    "error.next.flat_assembly": "La vista previa del submarino no cargó. Recarga la página; si sigue fallando, suelta un archivo tuyo.",
    "error.next.default": "Puedes reportarlo en GitHub con el nombre del error de arriba; no hace falta compartir el archivo.",
    "error.next.webgl": "Activa la aceleración por hardware en la configuración del navegador o abre esta página en otro navegador.",

    "measure.first": "Medir: toca un primer punto del modelo",
    "measure.second": "Medir: ahora toca un segundo punto",
    "measure.missed": "Medir: ese toque no cayó en el modelo, inténtalo otra vez",
    "measure.distance": "distancia {dist} (dx × dy × dz {parts}) (unidades del archivo, probablemente mm)",
    "measure.exploded_suffix": "; la vista explosionada separa las piezas, ponla en 0 para medir entre piezas",

    "share.local_only": "Los enlaces funcionan con las piezas de ejemplo y el submarino. Tus propios archivos se quedan en tu equipo, así que no tienen enlace.",
    "share.copied": "Enlace copiado. Abre esta pieza con este ángulo y este corte.",

    "assembly.badge.placed.label": "Colocada",
    "assembly.badge.placed.tooltip": "Colocada en su posición 3D en el ensamble",
    "assembly.badge.identity.label": "En el origen",
    "assembly.badge.identity.tooltip": "Colocada en el origen del ensamble (0, 0, 0)",
    "assembly.badge.unresolved.label": "Pieza faltante",
    "assembly.badge.unresolved.tooltip": "No se encontró el archivo de la pieza — aparece en el árbol pero no se muestra en 3D",
    "assembly.badge.undecodable.label": "Posición no disponible",
    "assembly.badge.undecodable.tooltip": "No se pudo leer la posición — se oculta en lugar de colocarse en el origen",

    "assembly.status_legend": "Leyenda de estados",

    "assembly.summary.total.label": "Total",
    "assembly.summary.total.tooltip": "Instancias declaradas",
    "assembly.summary.placed.label": "Colocadas",
    "assembly.summary.placed.tooltip": "Piezas colocadas con posición 3D",
    "assembly.summary.identity.label": "Identidad",
    "assembly.summary.identity.tooltip": "Piezas colocadas en el origen del ensamble",
    "assembly.summary.unresolved.label": "Sin resolver",
    "assembly.summary.unresolved.tooltip": "Archivos de pieza que faltan entre los archivos cargados",
    "assembly.summary.undecodable.label": "Sin decodificar",
    "assembly.summary.undecodable.tooltip": "Piezas cuya posición no se pudo leer (se ocultan en lugar de colocarse en el origen)",

    "assembly.root_default": "Raíz del ensamble",
    "assembly.breakdown": "({placed} colocadas, {identity} identidad, {unresolved} sin resolver, {undecodable} sin decodificar)",

    "assembly.node.missing": "Pieza que falta en el catálogo",
    "assembly.node.hide": "Ocultar instancia",
    "assembly.node.show": "Mostrar instancia",
    "assembly.node.restore_all": "Mostrar todas las instancias",
    "assembly.node.isolate": "Aislar instancia",
    "assembly.node.aria_toggle_vis": "Alternar visibilidad de {name}",
    "assembly.node.aria_isolate": "Aislar {name}",

    "assembly.inspector.empty": "Elige una pieza del árbol para ver su posición y orientación.",
    "assembly.inspector.unknown": "Instancia desconocida",
    "assembly.inspector.part_number": "Número de pieza",
    "assembly.inspector.placement": "Colocación",
    "assembly.inspector.geometry": "Geometría",
    "assembly.inspector.computing_geometry": "Calculando propiedades geométricas…",
    "assembly.inspector.vertices": "Vértices",
    "assembly.inspector.triangles": "Triángulos",
    "assembly.inspector.dimensions": "Dimensiones (X × Y × Z)",
    "assembly.inspector.surface_area": "Área superficial",
    "assembly.inspector.enclosed_volume": "Volumen encerrado",
    "assembly.inspector.geometry_note": "Calculado en el navegador a partir de la malla decodificada (unidades del archivo, probablemente mm).",
    "assembly.inspector.position_orientation": "Posición y orientación",
    "assembly.inspector.tech_details": "Detalles técnicos",
    "assembly.inspector.pairing_rule": "Regla de unión",
    "assembly.inspector.classification": "Clasificación",
    "assembly.inspector.object_tag": "Etiqueta de objeto",

    "assembly.notice.undecodable.title": "Posición no disponible",
    "assembly.notice.undecodable.body": "No se pudo leer la posición de esta pieza en el archivo. Se oculta de la vista 3D en lugar de colocarla en el origen.",
    "assembly.notice.unresolved.title": "Falta el archivo de la pieza",
    "assembly.notice.unresolved.body": "No se incluyó el archivo .CATPart de este componente. Permanece en el árbol del ensamble, pero su forma 3D no está disponible.",
    "assembly.notice.identity.title": "Colocada en el origen",
    "assembly.notice.identity.body": "No se guardó una posición separada para esta pieza, por lo que se coloca en el origen del ensamble (0, 0, 0).",

    "assembly.transform.aria_identity": "Tabla de coordenadas de identidad",
    "assembly.transform.aria_spatial": "Tabla de coordenadas espaciales",
    "assembly.transform.aria_quaternion": "Tabla de orientación por cuaternión",
    "assembly.transform.translation": "Traslación (mm)",
    "assembly.transform.rotation": "Rotación (grados)",
    "assembly.transform.quaternion": "Cuaternión (w primero)",

    "assembly.explode": "Separar",
    "assembly.switcher.aria": "Seleccionar producto raíz del ensamble",
    "assembly.search.placeholder": "Buscar una pieza por nombre",
  },
};

/**
 * Returns the active viewer language ("es" or "en") from a Document,
 * defaulting safely to "en" in headless/Node environments.
 *
 * @param {Document|any} [doc]
 * @returns {"en"|"es"}
 */
export function getLang(doc) {
  const d = doc || (typeof document !== "undefined" ? document : null);
  const raw =
    d && d.documentElement && d.documentElement.lang
      ? String(d.documentElement.lang)
      : "en";
  return raw.toLowerCase().startsWith("es") ? "es" : "en";
}

/**
 * Looks up a translation key in the active language (falling back to English,
 * then to the key itself) and interpolates `{param}` placeholders.
 *
 * @param {string} key
 * @param {Record<string, string|number>|null} [params]
 * @param {"en"|"es"|null} [lang]
 * @returns {string}
 */
export function t(key, params = null, lang = null) {
  const active = lang === "es" || lang === "en" ? lang : getLang();
  const table = DICTIONARY[active] || DICTIONARY.en;
  let template =
    Object.prototype.hasOwnProperty.call(table, key)
      ? table[key]
      : Object.prototype.hasOwnProperty.call(DICTIONARY.en, key)
      ? DICTIONARY.en[key]
      : key;
  if (params && typeof params === "object") {
    template = template.replace(/\{(\w+)\}/g, (match, name) =>
      Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : match,
    );
  }
  return template;
}

/**
 * Translates elements under `root` that declare explicit `data-i18n*` attributes:
 * - `data-i18n`: sets `textContent`
 * - `data-i18n-html`: sets `innerHTML` (for trusted dictionary markup such as `<strong>`)
 * - `data-i18n-title`: sets `title` attribute
 * - `data-i18n-aria-label`: sets `aria-label` attribute
 * - `data-i18n-placeholder`: sets `placeholder` attribute
 *
 * @param {ParentNode|Document|any} [root]
 * @param {"en"|"es"|null} [lang]
 */
export function translateDom(root, lang = null) {
  const scope = root || (typeof document !== "undefined" ? document : null);
  if (!scope || typeof scope.querySelectorAll !== "function") return;
  const active = lang || getLang(scope.ownerDocument || scope);

  for (const el of scope.querySelectorAll("[data-i18n]")) {
    const key = el.getAttribute("data-i18n");
    if (key) el.textContent = t(key, null, active);
  }
  for (const el of scope.querySelectorAll("[data-i18n-html]")) {
    const key = el.getAttribute("data-i18n-html");
    if (key) el.innerHTML = t(key, null, active);
  }
  for (const el of scope.querySelectorAll("[data-i18n-title]")) {
    const key = el.getAttribute("data-i18n-title");
    if (key) el.setAttribute("title", t(key, null, active));
  }
  for (const el of scope.querySelectorAll("[data-i18n-aria-label]")) {
    const key = el.getAttribute("data-i18n-aria-label");
    if (key) el.setAttribute("aria-label", t(key, null, active));
  }
  for (const el of scope.querySelectorAll("[data-i18n-placeholder]")) {
    const key = el.getAttribute("data-i18n-placeholder");
    if (key) el.setAttribute("placeholder", t(key, null, active));
  }
}
