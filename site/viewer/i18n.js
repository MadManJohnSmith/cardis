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
    [/^Loading WebAssembly decoder…$/, "Cargando el decodificador WebAssembly…"],
    [/^Decoder is still loading — your files are queued…$/, "El decodificador aún está cargando — tus archivos están en cola…"],
    [/^Reading uploaded files…$/, "Leyendo los archivos…"],
    [/^Unpacking (.+): (\d+)\/(\d+) entries…$/, "Descomprimiendo $1: $2/$3 entradas…"],
    [/^Unpacking: (\d+)\/(\d+) entries…$/, "Descomprimiendo: $1/$2 entradas…"],
    [/^Decoding assembly (.+): (\d+)\/(\d+) parts \((\d+)%\)…$/, "Decodificando el ensamble $1: $2/$3 piezas ($4%)…"],
    [/^No pending files from the home page were found \(they expire on refresh or after 10 minutes\)\. Drop your files here to open them\.$/,
      "No se encontraron archivos pendientes desde la página de inicio (caducan al recargar o tras 10 minutos). Suelta tus archivos aquí para abrirlos."],
    [/Skipped (\d+) entr(?:y|ies) in (.+?) \(unsupported compression\): (.+?)\./g,
      (m, n, archive, entries) => (n === "1"
        ? "Se omitió 1 entrada en " + archive + " (compresión no compatible): " + entries + "."
        : "Se omitieron " + n + " entradas en " + archive + " (compresión no compatible): " + entries + ".")],
    [/Opened (.+?); skipped (\d+) extra \.CATPart files? without a \.CATProduct: (.+?)\. Drop a \.CATProduct with its parts or choose a single \.CATPart\./g,
      (m, first, n, extras) => (n === "1"
        ? "Se abrió " + first + "; se omitió 1 archivo .CATPart adicional sin un .CATProduct: " + extras + ". Suelta un .CATProduct con sus piezas o elige un solo .CATPart."
        : "Se abrió " + first + "; se omitieron " + n + " archivos .CATPart adicionales sin un .CATProduct: " + extras + ". Suelta un .CATProduct con sus piezas o elige un solo .CATPart.")],
    [/\(\+(\d+) more\)/g, "(+$1 más)"],
    [/^Dismiss$/, "Descartar"],
    [/^the viewer failed to initialise$/, "el visor no pudo iniciar"],
    [/^Failed to load flat assembly$/, "No se pudo cargar el ensamble plano"],
    [/^Failed to load assembly$/, "No se pudo cargar el ensamble"],
    [/^decoding product (.+)…$/, "decodificando el producto $1…"],
    [/^decoding (\d[\d,]*) assembly parts…$/, "decodificando $1 piezas del ensamble…"],
    [/^decoding (.+) \(([\d,]+) B\)…$/, "decodificando $1 ($2 B)…"],
    [/^Loading S42 mesh preview: (\d+)\/(\d+) parts \((\d+)%\)…$/, "Cargando la vista previa del S42: $1/$2 piezas ($3%)…"],
    [/^Preparing the S42 mesh view: 0\/(\d+) parts…$/, "Preparando la vista del S42: 0/$1 piezas…"],
    [/^Decoding S42 mesh view: (\d+)\/(\d+) parts \((\d+)%\)…$/, "Decodificando la vista del S42: $1/$2 piezas ($3%)…"],
    [/^Export…$/, "Exportar…"],
    [/^Exporting…$/, "Exportando…"],
    [/^No visible triangles to export\. Show at least one part or switch to Entire model\.$/, "No hay triángulos visibles para exportar. Muestra al menos una pieza o cambia a Modelo completo."],
    [/^No exportable triangles are currently loaded\.$/, "No hay triángulos exportables cargados en este momento."],
    [/^Export failed: (.+)$/, "Error al exportar: $1"],
    [/^(\d[\d,]*) triangles? · (\d[\d,]*) of (\d[\d,]*) instances$/, "$1 triángulos · $2 de $3 instancias"],
    [/^(\d[\d,]*) triangles? · (\d[\d,]*) of (\d[\d,]*) bodies$/, "$1 triángulos · $2 de $3 cuerpos"],
    [/^(\d[\d,]*) triangles? · entire model$/, "$1 triángulos · modelo completo"],
    [/^(\d[\d,]*) triangles? · visible only$/, "$1 triángulos · solo visibles"],
    [/unique part meshes decoded/, "mallas de piezas únicas decodificadas"],
    [/ decoded parts$/, " piezas decodificadas"],
    [/: decode failed$/, ": no se pudo decodificar"],
    [/the export carries no drawable surface/, "la exportación no trae ninguna superficie que dibujar"],
    [/ vertices decoded, /, " vértices decodificados, "],
    [/(\d[\d,]*) vertices/, "$1 vértices"],
    [/(\d[\d,]*) triangles/, "$1 triángulos"],
    [/^(\d+) loops?$/, "$1 lazos"],
    [/^Partial mesh · (.+) skipped$/, "Malla parcial · $1 omitidos"],
    [/^Partial mesh · (.+) records skipped$/, "Malla parcial · $1 registros omitidos"],
    [/^Estimated seams · (.+) loops$/, "Uniones estimadas · $1 lazos"],
    [/^Estimated surface grids · (.+) grids$/, "Rejillas estimadas · $1 rejillas"],
    [/^Untrimmed curved surfaces · (.+)$/, "Superficies curvas sin recortar · $1"],
    [/^Mesh is viewable, but some surfaces were skipped or estimated\.$/, "La malla se puede ver, pero algunas superficies se omitieron o se estimaron."],
    [/\(points and curves only, no 3D surface\)$/, "(solo puntos y curvas, sin superficie 3D)"],
    [/^Technical details$/, "Detalles técnicos"],
    [/^Ready$/, "Lista"], [/^Check failed$/, "Revisión fallida"],
    [/^Status$/, "Estado"], [/^Vertices$/, "Vértices"], [/^Triangles$/, "Triángulos"],
    [/^Size$/, "Tamaño"], [/^Issue$/, "Problema"],
    [/^Document$/, "Documento"], [/^CATIA version$/, "Versión de CATIA"],
    [/^File type$/, "Tipo de archivo"], [/^File size$/, "Tamaño del archivo"],
    [/^Part$/, "Pieza"], [/^Assembly$/, "Ensamble"],
    [/^No mesh available — the file could not be decoded\.$/, "Sin malla disponible: no se pudo decodificar el archivo."],
    [/^No 3D geometry$/, "Sin geometría 3D"],
    [/^No named features found$/, "No se encontraron operaciones con nombre"],
    [/^(\d+) parametric feature record\(s\) listed by name \(not 3D geometry\)\.$/, "$1 registro(s) de operaciones paramétricas listados por nombre (no geometría 3D)."],
    [/^(.+): (\d+) feature record\(s\) in this part \(name list only, not 3D geometry\)\.$/, "$1: $2 registro(s) de operación en esta pieza (solo lista de nombres, no geometría 3D)."],
    [/^failed check$/, "prueba fallida"], [/^vertices$/, "vértices"], [/^triangles$/, "triángulos"],
    [/^degenerate$/, "degenerados"], [/^bounding box$/, "caja envolvente"], [/^warnings$/, "advertencias"],
    [/^no file loaded$/, "sin archivo cargado"],
    [/^Select a part in the tree to view its position and orientation\.$/, "Elige una pieza del árbol para ver su posición y orientación."],
    [/^Restore all instances$/, "Mostrar todas las instancias"],
    [/^Show All$/, "Mostrar todo"],
    [/^Hide Others$/, "Ocultar demás"],
    [/^Ghost Others$/, "Transparentar"],
    [/^Export CSV$/, "Exportar CSV"],
    [/^Export JSON$/, "Exportar JSON"],
    [/^Total declared instances$/, "Instancias declaradas"],
    [/^Parts placed with a 3D position$/, "Piezas colocadas con posición 3D"],
    [/^Parts placed at the assembly origin$/, "Piezas colocadas en el origen del ensamble"],
    [/^Parts whose position could not be read \(hidden instead of placed at origin\)$/, "Piezas cuya posición no se pudo leer (se ocultan en lugar de colocarse en el origen)"],
    [/^Part files missing from the loaded files$/, "Archivos de pieza que faltan entre los archivos cargados"],
    [/^Placed at its 3D position in the assembly$/, "Colocada en su posición 3D en el ensamble"],
    [/^Placed at the assembly origin \(0, 0, 0\)$/, "Colocada en el origen del ensamble (0, 0, 0)"],
    [/^Part file not found — listed in the tree but not shown in 3D$/, "No se encontró el archivo de la pieza — aparece en el árbol pero no se muestra en 3D"],
    [/^Position could not be read — hidden instead of placed at the origin$/, "No se pudo leer la posición — se oculta en lugar de colocarse en el origen"],
    [/^Part missing from catalog$/, "Pieza que falta en el catálogo"],
    [/^Hide instance$/, "Ocultar instancia"],
    [/^Show instance$/, "Mostrar instancia"],
    [/^Isolate instance$/, "Aislar instancia"],
    [/^Toggle visibility for (.+)$/, "Alternar visibilidad de $1"],
    [/^Isolate (.+)$/, "Aislar $1"],
    [/^Spatial coordinates table$/, "Tabla de coordenadas espaciales"],
    [/^Identity coordinates table$/, "Tabla de coordenadas de identidad"],
    [/^Quaternion orientation table$/, "Tabla de orientación por cuaternión"],
    [/^Select root assembly product$/, "Seleccionar producto raíz del ensamble"],
    [/^Status legend$/, "Leyenda de estados"],
    [/^Position & orientation$/, "Posición y orientación"],
    [/^Translation \(mm\)$/, "Traslación (mm)"],
    [/^Rotation \(deg\)$/, "Rotación (grados)"],
    [/^Quaternion \(w-first\)$/, "Cuaternión (w primero)"],
    [/^Part Number$/, "Número de pieza"], [/^Placement$/, "Colocación"],
    [/^Pairing Rule$/, "Regla de unión"], [/^Classification$/, "Clasificación"],
    [/^Object Tag$/, "Etiqueta de objeto"], [/^Coordinate Transform$/, "Transformación de coordenadas"],
    [/^Placed$/, "Colocada"], [/^At origin$/, "En el origen"],
    [/^Missing part$/, "Pieza faltante"], [/^Placement unavailable$/, "Posición no disponible"],
    [/^Missing part file$/, "Falta el archivo de la pieza"],
    [/^Placed at origin$/, "Colocada en el origen"],
    [/^The position of this part could not be read from the file\. It is hidden from the 3D view rather than placed at the origin\.$/, "No se pudo leer la posición de esta pieza en el archivo. Se oculta de la vista 3D en lugar de colocarla en el origen."],
    [/^The \.CATPart file for this component was not included\. It remains listed in the assembly tree, but its 3D shape is not available\.$/, "No se incluyó el archivo .CATPart de este componente. Permanece en el árbol del ensamble, pero su forma 3D no está disponible."],
    [/^No separate position was stored for this part, so it is placed at the assembly origin \(0, 0, 0\)\.$/, "No se guardó una posición separada para esta pieza, por lo que se coloca en el origen del ensamble (0, 0, 0)."],
    [/^Geometry$/, "Geometría"],
    [/^Dimensions \(X × Y × Z\)$/, "Dimensiones (X × Y × Z)"],
    [/^Surface area$/, "Área superficial"],
    [/^Enclosed volume$/, "Volumen encerrado"],
    [/^Closure$/, "Cierre"],
    [/^Closed manifold$/, "Variedad cerrada"],
    [/^Open shell$/, "Cáscara abierta"],
    [/^Non-manifold$/, "No variedad"],
    [/^Unverified$/, "Sin verificar"],
    [/^Unavailable \(open shell\)$/, "No disponible (cáscara abierta)"],
    [/^Unavailable \(non-manifold mesh\)$/, "No disponible (malla no variedad)"],
    [/^Unavailable \(closure unverified\)$/, "No disponible (cierre sin verificar)"],
    [/^Computing geometric properties…$/, "Calculando propiedades geométricas…"],
    [/^Computed in browser from decoded mesh \(file units, most likely mm\)\.$/, "Calculado en el navegador a partir de la malla decodificada (unidades del archivo, probablemente mm)."],
    [/^Unknown Instance$/, "Instancia desconocida"], [/^Unresolved Part$/, "Pieza sin resolver"],
    [/^Locate file$/, "Ubicar archivo"],
    [/^Identity$/, "Identidad"],
    [/^Unresolved$/, "Sin resolver"], [/^Undecodable$/, "Sin decodificar"],
    [/^Undecodable Placement$/, "Posición sin decodificar"],
    [/^Assembly Root$/, "Raíz del ensamble"],
    [/(\d+) placed\b/, "$1 colocadas"], [/(\d+) identity\b/, "$1 identidad"],
    [/(\d+) unresolved/, "$1 sin resolver"], [/(\d+) undecodable/, "$1 sin decodificar"],
    [/(\d+) instances\b/, "$1 instancias"], [/(\d+) instance\b/, "$1 instancia"],
    [/(\d+) meshes\b/, "$1 mallas"],
    [/^size (.+) (mm|cm|in) \(assumed file units: mm\)$/, "tamaño $1 $2 (unidades supuestas del archivo: mm)"],
    [/^size (.+) (mm|cm|in) \(converted from assumed mm\)$/, "tamaño $1 $2 (convertido desde mm supuestos)"],
    [/^size (.+) \(file units, most likely mm\)$/, "tamaño $1 (unidades del archivo, probablemente mm)"],
    [/^Assumed file units: mm$/, "Unidades supuestas del archivo: mm"],
    [/^Converted from assumed file units: mm$/, "Convertido desde unidades supuestas del archivo: mm"],
    [/^Distance: click a first point on the model$/, "Distancia: haz clic en un primer punto del modelo"],
    [/^Distance: now click a second point$/, "Distancia: ahora haz clic en un segundo punto"],
    [/^Face angle: click a first face on the model$/, "Ángulo entre caras: haz clic en una primera cara del modelo"],
    [/^Face angle: now click a second face$/, "Ángulo entre caras: ahora haz clic en una segunda cara"],
    [/^Parallel faces: click a first face on the model$/, "Caras paralelas: haz clic en una primera cara del modelo"],
    [/^Parallel faces: now click a second parallel face$/, "Caras paralelas: ahora haz clic en una segunda cara paralela"],
    [/^Faces are not parallel \(([^)]+) apart; max ([^)]+)\)\. Select two parallel faces\.$/, "Las caras no son paralelas ($1 de diferencia; máx. $2). Selecciona dos caras paralelas."],
    [/^sample fetch failed: (\d+)$/, "no se pudo cargar el ejemplo: $1"],
    [/^This does not look like a CATIA V5 file\. .*$/, "No parece un archivo CATIA V5. Revisa que sea un .CATPart o .CATProduct guardado con CATIA V5, no con V4 ni 3DEXPERIENCE."],
    [/^The file seems to be cut short\. .*$/, "El archivo parece estar incompleto. Descárgalo o cópialo de nuevo y vuelve a soltarlo aquí."],
    [/^A file the assembly needs is missing\. .*$/, "Falta un archivo que el ensamble necesita. Suelta el .CATProduct junto con todos sus .CATPart, o un .zip con la carpeta completa."],
    [/^This ZIP archive is larger than the browser safety limit\. .*$/, "Este archivo ZIP supera el límite de seguridad del navegador. Descomprímelo en tu computadora y suelta aquí directamente la carpeta o los archivos .CATProduct y .CATPart."],
    [/^The file holds no surface this reader can draw yet\. .*$/, "El archivo no trae ninguna superficie que este lector sepa dibujar todavía. Sus detalles en los paneles siguen siendo válidos. Si esperabas ver una forma, puedes reportarlo con la versión de CATIA del archivo."],
    [/^This kind of surface is not decoded yet\. .*$/, "Este tipo de superficie todavía no se decodifica. Puedes reportarlo; no hace falta compartir el archivo."],
    [/^The mesh came out broken\. .*$/, "La malla salió dañada. Puedes reportarlo con el nombre del error de arriba."],
    [/^Your browser could not start the decoder\. .*$/, "Tu navegador no pudo iniciar el decodificador. Prueba con una versión reciente de Chrome, Firefox, Edge o Safari."],
    [/^The submarine preview could not load\. .*$/, "La vista previa del submarino no cargó. Recarga la página; si sigue fallando, suelta un archivo tuyo."],
    [/^The file dropped on the home page expired before it could open\. Drop the file here again\.$/, "El archivo que soltaste en la página principal caducó antes de abrirse. Vuelve a soltarlo aquí."],
    [/^Browser storage blocked passing the file from the home page\. Drop the file here directly\.$/, "El almacenamiento del navegador impidió pasar el archivo desde la página principal. Suéltalo aquí directamente."],
    [/^No pending file was found from the home page\. Drop the file here again\.$/, "No se encontró ningún archivo pendiente desde la página principal. Vuelve a soltarlo aquí."],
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
    [/^Origin axes$/, "Ejes de origen"],
    [/^(\d[\d,]*) of (\d[\d,]*)$/, "$1 de $2"],
    [/^(\d[\d,]*) parts · Flat mesh preview$/, "$1 piezas · Vista previa de malla plana"],
    [/^part · Flat mesh preview$/, "pieza · Vista previa de malla plana"],
    [/^parts · Flat mesh preview$/, "piezas · Vista previa de malla plana"],
    [/^(\d[\d,]*) parts$/, "$1 piezas"],
    [/^Flat mesh preview \(world-space geometry\)$/, "Vista previa de malla plana (geometría en coordenadas globales)"],
    [/^Repeated CATProduct occurrences and placement transforms are not reconstructed in this preview\.$/, "Las ocurrencias repetidas de CATProduct y las transformaciones de posición no se reconstruyen en esta vista previa."],
    [/^Mode$/, "Modo"],
    [/^(\d+) × (\d+) · PNG · Transparent$/, "$1 × $2 · PNG · Transparente"],
    [/^(\d+) × (\d+) · PNG · Opaque$/, "$1 × $2 · PNG · Opaco"],
    [/^Image copied to clipboard\.$/, "Imagen copiada al portapapeles."],
    [/^Could not copy image to clipboard; use Download PNG\.$/, "No se pudo copiar la imagen al portapapeles; usa Descargar PNG."],
    [/^PNG downloaded\.$/, "PNG descargado."],
    [/^Could not render snapshot\.$/, "No se pudo generar la captura."],
    [/^You can report it on GitHub with the error name above; the file itself is not needed\.$/, "Puedes reportarlo en GitHub con el nombre del error de arriba; no hace falta compartir el archivo."],
    [/^Fetching remote model…$/, "Descargando el modelo remoto…"],
    [/^Fetching (\d+) remote files…$/, "Descargando $1 archivos remotos…"],
    [/^Fetching remote file (\d+)\/(\d+)…$/, "Descargando archivo remoto $1/$2…"],
    [/^Failed to load remote model$/, "No se pudo cargar el modelo remoto"],
    [/^Please enter at least one HTTPS URL\.$/, "Ingresa al menos una URL HTTPS."],
    [/^Direct link copied\.$/, "Enlace directo copiado."],
    [/^Embed snippet copied\.$/, "Código iframe copiado."],
    [/^Select and copy the text above\.$/, "Selecciona y copia el texto de arriba."],
    [/^Only https:\/\/ URLs are allowed for remote models .*$/, "Solo se permiten URLs https:// para modelos remotos (o http://localhost y http://127.0.0.1 para desarrollo local)."],
    [/^Check that the URL is spelled correctly and publicly reachable without authentication\.$/, "Revisa que la URL esté bien escrita y sea accesible públicamente sin autenticación."],
    [/^The remote download exceeded the browser safety limit .*$/, "La descarga remota superó el límite de seguridad del navegador (128 MiB por archivo, 512 MiB en total). Descarga los archivos y ábrelos desde tu equipo."],
    [/^The hosting server blocked cross-origin browser requests \(CORS\)\. .*$/, "El servidor remoto bloqueó la petición del navegador por CORS. Configura Access-Control-Allow-Origin en el servidor o descarga el archivo y suéltalo aquí."],
    [/^Distance · /, "Distancia · "],
    [/^Face angle · (\S+) \(2 faces\)$/, "Ángulo entre caras · $1 (2 caras)"],
    [/^Parallel faces · (.+?) \(clearance\)/, "Caras paralelas · $1 (separación)"],
    [/; the exploded view moves parts apart, so set it to 0 to measure between parts$/, "; la vista explosionada separa las piezas, ponla en 0 para medir entre piezas"],
    [/^Remove measurement$/, "Quitar medición"],
    [/^Measure: could not read a face normal on that triangle, try another face$/, "Medir: no se pudo leer la normal de esa cara, prueba con otra"],
    [/^sample fetch failed: (.+)$/, "no se pudo cargar el ejemplo: $1"],
    [/^Could not fetch sample ("[^"]*") \((HTTP [^)]*)\)\.$/, "No se pudo descargar el ejemplo $1 ($2)."],
    [/^Could not fetch sample ("[^"]*"): (.*)$/, "No se pudo descargar el ejemplo $1: $2"],
    [/^Check your network connection and try again, or drop a local \.CATPart file instead\.$/, "Revisa tu conexión e inténtalo de nuevo, o suelta un archivo .CATPart de tu equipo."],
    [/(^|\D)1 extra \.CATPart file ignored — a \.CATProduct file is required to load an assembly\./, "$11 archivo .CATPart adicional ignorado: se necesita un .CATProduct para cargar un ensamble."],
    [/(\d+) extra \.CATPart files? ignored — a \.CATProduct file is required to load an assembly\./, "$1 archivos .CATPart adicionales ignorados: se necesita un .CATProduct para cargar un ensamble."],
    [/^3D graphics context lost — waiting to recover…$/, "Se perdió el contexto gráfico 3D; esperando a que se recupere…"],
    [/^The browser's 3D graphics context was lost \(GPU reset or memory pressure\)\. .*$/, "El navegador perdió el contexto gráfico 3D (reinicio de la GPU o falta de memoria). El dibujo está en pausa hasta que se recupere."],
    [/^Wait a moment for the browser to restore the 3D context, .*$/, "Espera un momento a que el navegador restaure el contexto 3D, o recarga la página si no se recupera."],
    [/3D graphics context restored\.$/, "contexto gráfico 3D restaurado."],
    [/^Mesh$/, "Malla"],
    [/^Flat world-space mesh preview$/, "Vista previa de malla plana en coordenadas globales"],
    [/^Container metadata$/, "Metadatos del contenedor"],
    [/^Spatial coordinates$/, "Coordenadas espaciales"],
    [/^Identity coordinates$/, "Coordenadas de identidad"],
    [/^1 part$/, "1 pieza"],
    [/^Transform unresolvable from binary records\. Anti-masking invariant strictly enforced\.$/, "No se puede resolver la transformación desde los registros binarios. No se oculta ni se sustituye por la identidad."],
    [/^No _Position transform declared in CATProduct pool\. Placed at canonical identity origin\.$/, "El CATProduct no declara una transformación _Position. Se coloca en el origen identidad."],
    [/^Gate: spec §3\.4 \($/, "Criterio: spec §3.4 ("],
    [/^(\d[\d,]*) framed feature-name record\(s\), byte order — a name census of the parametric records\.$/, "$1 registros de nombres de operaciones, en orden de bytes: un censo de nombres de los registros paramétricos."],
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
  var root = document.querySelector("#main") || document.querySelector(".viewer-grid") || document.body;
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
