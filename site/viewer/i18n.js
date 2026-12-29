/* Spanish for the viewer's own messages. The viewer writes its status line,
   panels and badges in English; on a page in Spanish (<html lang="es">) this
   watches the page and rewrites the known phrases as they appear. Technical
   identifiers (check names, error classes, record types, file names) stay as
   the decoder reports them. Nothing here changes what is decoded or shown,
   only the words around it. */
(function () {
  if (document.documentElement.lang !== "es") return;
  // Whole-phrase rules first, then the shorter ones that appear inside longer text.
  var RULES = [
    [/^Drop a \.CATPart, \.CATProduct, or \.zip — runs fully in your browser\.$/, "Suelta un .CATPart, .CATProduct o .zip: todo se procesa en tu navegador."],
    [/^the viewer failed to initialise$/, "el visor no pudo iniciar"],
    [/^Failed to load flat assembly$/, "No se pudo cargar el ensamble plano"],
    [/^Failed to load assembly$/, "No se pudo cargar el ensamble"],
    [/^decoding product (.+)…$/, "decodificando el producto $1…"],
    [/^decoding (\d[\d,]*) assembly parts…$/, "decodificando $1 piezas del ensamble…"],
    [/^decoding (.+) \(([\d,]+) B\)…$/, "decodificando $1 ($2 B)…"],
    [/^Loading S42 mesh preview: (\d+)\/(\d+) parts \((\d+)%\)…$/, "Cargando la vista previa del S42: $1/$2 piezas ($3%)…"],
    [/^Preparing the S42 mesh view: 0\/(\d+) parts…$/, "Preparando la vista del S42: 0/$1 piezas…"],
    [/^Decoding S42 mesh view: (\d+)\/(\d+) parts \((\d+)%\)…$/, "Decodificando la vista del S42: $1/$2 piezas ($3%)…"],
    [/unique part meshes decoded/, "mallas de piezas únicas decodificadas"],
    [/ decoded parts$/, " piezas decodificadas"],
    [/: decode failed$/, ": no se pudo decodificar"],
    [/the export carries no drawable surface/, "la exportación no trae ninguna superficie que dibujar"],
    [/ vertices decoded, /, " vértices decodificados, "],
    [/(\d[\d,]*) vertices/, "$1 vértices"],
    [/(\d[\d,]*) triangles/, "$1 triángulos"],
    [/^(\d+) loops?$/, "$1 lazos"],
    [/^Partial mesh · (.+) records declined$/, "Malla parcial · $1 registros omitidos"],
    [/^Inferred welds \(dup-pin\) · (.+) loops$/, "Uniones deducidas (dup-pin) · $1 lazos"],
    [/^Inferred grid connectivity · (.+) grids$/, "Conectividad de rejilla deducida · $1 rejillas"],
    [/^Untrimmed B-spline surfaces · (.+)$/, "Superficies B-spline sin recortar · $1"],
    [/^the §3\.4 gate — the _score_export mirror$/, "la revisión §3.4, igual a _score_export"],
    [/^failed check$/, "prueba fallida"], [/^vertices$/, "vértices"], [/^triangles$/, "triángulos"],
    [/^degenerate$/, "degenerados"], [/^bounding box$/, "caja envolvente"], [/^warnings$/, "advertencias"],
    [/^no file loaded$/, "sin archivo cargado"],
    [/^Select an instance to view transform and pairing details\.$/, "Elige una instancia para ver su transformación y sus uniones."],
    [/^Restore all instances$/, "Mostrar todas las instancias"],
    [/^Total declared instances$/, "Instancias declaradas"],
    [/^Instances placed with 3D transform$/, "Instancias colocadas con transformación 3D"],
    [/^Instances with identity origin placement$/, "Instancias en el origen"],
    [/^Component parts missing from catalog \(never omitted\)$/, "Piezas de componente que faltan en el catálogo (nunca se omiten)"],
    [/^Undecodable placements \(anti-masking enforced\)$/, "Posiciones sin decodificar (nunca se inventan)"],
    [/^Instance placed at spatial 3D transform$/, "Instancia colocada con transformación espacial 3D"],
    [/^Default identity placement at origin$/, "Posición de identidad predeterminada en el origen"],
    [/^Part missing from catalog — not rendered in 3D scene \(never omitted from tree\)$/, "Pieza que falta en el catálogo — no se dibuja en la escena 3D (nunca se omite del árbol)"],
    [/^Transform unresolvable — anti-masking: never falls back to identity origin$/, "Transformación sin resolver — antienmascaramiento: nunca vuelve al origen de identidad"],
    [/^Part missing from catalog$/, "Pieza que falta en el catálogo"],
    [/^Hide instance$/, "Ocultar instancia"],
    [/^Show instance$/, "Mostrar instancia"],
    [/^Isolate instance$/, "Aislar instancia"],
    [/^Toggle visibility for (.+)$/, "Alternar visibilidad de $1"],
    [/^Isolate (.+)$/, "Aislar $1"],
    [/^Spatial coordinates table$/, "Tabla de coordenadas espaciales"],
    [/^Identity coordinates table$/, "Tabla de coordenadas de identidad"],
    [/^Select root assembly product$/, "Seleccionar producto raíz del ensamble"],
    [/^Translation \(mm\)$/, "Traslación (mm)"],
    [/^Quaternion \(w-first\)$/, "Cuaternión (w primero)"],
    [/^Part Number$/, "Número de pieza"], [/^Pairing Rule$/, "Regla de unión"],
    [/^Classification$/, "Clasificación"], [/^Object Tag$/, "Etiqueta de objeto"],
    [/^Coordinate Transform$/, "Transformación de coordenadas"],
    [/^Unknown Instance$/, "Instancia desconocida"], [/^Unresolved Part$/, "Pieza sin resolver"],
    [/^Undecodable Placement$/, "Posición sin decodificar"],
    [/^Origin Identity Default$/, "Identidad de origen predeterminada"],
    [/^Transform unresolvable from binary records\. Anti-masking invariant strictly enforced: this instance is never defaulted to origin identity\.$/, "No se puede resolver la transformación desde los registros binarios. Se aplica estrictamente el antienmascaramiento: esta instancia nunca toma la identidad de origen por defecto."],
    [/^Component \.CATPart file missing from uploaded catalog\. The instance is classified and visible in the tree, but 3D geometry is not available\.$/, "Falta el archivo .CATPart del componente en el catálogo cargado. La instancia está clasificada y visible en el árbol, pero la geometría 3D no está disponible."],
    [/^No _Position transform declared in CATProduct pool\. Placed at canonical identity origin\.$/, "No se declaró ninguna transformación _Position en el grupo del CATProduct. Colocada en el origen de identidad canónico."],
    [/^Placed$/, "Colocada"], [/^Identity$/, "Identidad"],
    [/^Unresolved$/, "Sin resolver"], [/^Undecodable$/, "Sin decodificar"],
    [/^Assembly Root$/, "Raíz del ensamble"],
    [/(\d+) placed\b/, "$1 colocadas"], [/(\d+) identity\b/, "$1 identidad"],
    [/(\d+) unresolved/, "$1 sin resolver"], [/(\d+) undecodable/, "$1 sin decodificar"],
    [/(\d+) instances\b/, "$1 instancias"], [/(\d+) instance\b/, "$1 instancia"],
    [/(\d+) meshes\b/, "$1 mallas"],
    [/^the sanity gate passes on any non-empty manifold mesh — this export is not complete$/, "la revisión aprueba cualquier malla manifold no vacía: esta exportación no está completa"],
    [/^no export — the decode failed \(see the classified error\)$/, "sin exportación — la decodificación falló (consulta el error clasificado)"],
    [/^size (.+) \(file units, most likely mm\)$/, "tamaño $1 (unidades del archivo, probablemente mm)"],
    [/^sample fetch failed: (\d+)$/, "no se pudo cargar el ejemplo: $1"],
    [/^This does not look like a CATIA V5 file\. .*$/, "No parece un archivo CATIA V5. Revisa que sea un .CATPart o .CATProduct guardado con CATIA V5, no con V4 ni 3DEXPERIENCE."],
    [/^The file seems to be cut short\. .*$/, "El archivo parece estar incompleto. Descárgalo o cópialo de nuevo y vuelve a soltarlo aquí."],
    [/^A file the assembly needs is missing\. .*$/, "Falta un archivo que el ensamble necesita. Suelta el .CATProduct junto con todos sus .CATPart, o un .zip con la carpeta completa."],
    [/^The file holds no surface this reader can draw yet\. .*$/, "El archivo no trae ninguna superficie que este lector sepa dibujar todavía. Sus detalles en los paneles siguen siendo válidos. Si esperabas ver una forma, puedes reportarlo con la versión de CATIA del archivo."],
    [/^This kind of surface is not decoded yet\. .*$/, "Este tipo de superficie todavía no se decodifica. Puedes reportarlo; no hace falta compartir el archivo."],
    [/^The mesh came out broken\. .*$/, "La malla salió dañada. Puedes reportarlo con el nombre del error de arriba."],
    [/^Your browser could not start the decoder\. .*$/, "Tu navegador no pudo iniciar el decodificador. Prueba con una versión reciente de Chrome, Firefox, Edge o Safari."],
    [/^The submarine preview could not load\. .*$/, "La vista previa del submarino no cargó. Recarga la página; si sigue fallando, suelta un archivo tuyo."],
    [/^Measure: tap a first point on the model$/, "Medir: toca un primer punto del modelo"],
    [/^Measure: now tap a second point$/, "Medir: ahora toca un segundo punto"],
    [/^Measure: that tap missed the model, try again$/, "Medir: ese toque no cayó en el modelo, inténtalo otra vez"],
    [/^distance (\S+) \(dx × dy × dz (.+?)\) \(file units, most likely mm\)(; the exploded view moves parts apart, so set it to 0 to measure between parts)?$/,
      (m, d, p, x) => "distancia " + d + " (dx × dy × dz " + p + ") (unidades del archivo, probablemente mm)" +
        (x ? "; la vista explosionada separa las piezas, ponla en 0 para medir entre piezas" : "")],
    [/^Links work for the sample parts and the submarine\. Your own files stay on your device, so they have no link\.$/, "Los enlaces funcionan con las piezas de ejemplo y el submarino. Tus propios archivos se quedan en tu equipo, así que no tienen enlace."],
    [/^Link copied\. It opens this part with this angle and cut\.$/, "Enlace copiado. Abre esta pieza con este ángulo y este corte."],
    [/^This browser cannot draw 3D: WebGL is turned off or not available\.$/, "Este navegador no puede dibujar en 3D: WebGL está desactivado o no está disponible."],
    [/^Turn on hardware acceleration in the browser's settings, or open this page in another browser\.$/, "Activa la aceleración por hardware en la configuración del navegador o abre esta página en otro navegador."],
    [/^Full screen$/, "Pantalla completa"], [/^Exit full screen$/, "Salir de pantalla completa"],
    [/^(\d[\d,]*) of (\d[\d,]*)$/, "$1 de $2"],
    [/^You can report it on GitHub with the error name above; the file itself is not needed\.$/, "Puedes reportarlo en GitHub con el nombre del error de arriba; no hace falta compartir el archivo."],
  ];
  var ATTRS = ["aria-label", "title"];
  function tr(text) {
    var out = text;
    for (var i = 0; i < RULES.length; i++) out = out.replace(RULES[i][0], RULES[i][1]);
    return out;
  }
  function trAttrs(el) {
    if (el.nodeType !== 1 || el.tagName === "SCRIPT" || el.tagName === "CODE") return;
    for (var i = 0; i < ATTRS.length; i++) {
      var name = ATTRS[i];
      var raw = el.getAttribute(name);
      if (!raw) continue;
      var trimmed = raw.trim();
      if (!trimmed) continue;
      var done = tr(trimmed);
      if (done !== trimmed) el.setAttribute(name, raw.replace(trimmed, done));
    }
  }
  function walk(node) {
    if (node.nodeType === 3) {
      var raw = node.nodeValue, trimmed = raw.trim();
      if (!trimmed) return;
      var done = tr(trimmed);
      if (done !== trimmed) node.nodeValue = raw.replace(trimmed, done);
      return;
    }
    if (node.nodeType !== 1 || node.tagName === "SCRIPT" || node.tagName === "CODE") return;
    trAttrs(node);
    for (var c = node.firstChild; c; c = c.nextSibling) walk(c);
  }
  var root = document.querySelector(".viewer-grid") || document.body;
  walk(root);
  new MutationObserver(function (list) {
    list.forEach(function (m) {
      if (m.type === "characterData") walk(m.target);
      else if (m.type === "attributes") trAttrs(m.target);
      else m.addedNodes.forEach(walk);
    });
  }).observe(root, {
    subtree: true,
    childList: true,
    characterData: true,
    attributes: true,
    attributeFilter: ATTRS,
  });
})();
