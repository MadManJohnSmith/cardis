# Prototipo D1: diff de archivos CATPart (2026-11-29)

> **2026-12-14 (N-533):** el script se fusiono en el paquete. Ya no existe
> `scripts/triage/catpart_diff.py`; usa `catpart-diff A B --json`
> (documento `version-diff-v1`) y `--sections` para las secciones de este
> prototipo que version-diff-v1 no cubre (`catpart.diff.sections`:
> document_name, contenedores, area/cierre de malla y distancia aproximada
> A<->B, ahora en Python puro sin numpy/scipy). La version-diff-v1 ya
> cubre tamano, sha256, version, conteos, caja y volumen. El Par 1 de
> abajo se re-derivo con el paquete en el corpus Dev local
> (`CATIA_vol/SP02_ALPHA/SP02_BETA5_SEPA2_PRINCIPALE.CATPart`, 783428 B,
> contra `catia_lucas/SP02_BETA/SP02_BETA5_SEPA2_PRINCIPALE.CATPart`,
> 763154 B): mismos conteos, areas y distancias. El resto de esta nota es
> el registro original.

Pregunta del dueno: un agente que cree, edite y compare versiones de
archivos CATIA. Respuesta del prototipo: **crear/editar no es factible
sin CATIA** (parser de solo lectura); **comparar SI lo es hoy**, con
`scripts/triage/catpart_diff.py`.

Uso:

    python scripts/triage/catpart_diff.py A.CATPart B.CATPart [--json]

El script reutiliza la API del paquete `catpart`:
`catpart.cli.build_inspect_report` (secciones 1-2),
`catpart.geometry.export._export_data` (malla L2: pool G2 + facetas G3),
`catpart.geometry.mesh` (invariantes) y `catpart.version` via el report.
Distancia aproximada: `scipy.spatial.cKDTree` si esta instalado; si no,
fuerza bruta numpy sobre una muestra acotada (<=2000 vertices por lado,
stride determinista) — en esta maquina se uso la via numpy (el .venv del
repo no tiene scipy); ambos casos se imprimen, nunca en silencio.

## Que detecta (por seccion)

1. **Archivo**: tamano, sha256, version detectada (p.ej. V5R19SP0HF0),
   kind (part/product/not-a-catpart) y el `document_name` guardado por
   CATIA al salvar.
2. **Arbol de contenedores**: nodos agregados / quitados / cambiados por
   nombre (`parent_name`, `table_id`, `index`, `stream_id`, `weight`,
   `guid`). Los GUID cambian en cada salvado (ids de objeto por sesion),
   asi que el cambio de GUID marca "fue resalvado"; el senal semantica
   fuerte es agregar/quitar contenedores.
3. **Geometria (malla L2, la teselacion guardada)**: conteo de
   vertices/triangulos, caja envolvente, area (suma de triangulos),
   volumen con signo (marcado NO fiable si la malla no cierra) y
   distancia aproximada A->B y B->A (max y media del vecino mas cercano
   entre vertices muestreados).
4. Clases de error/decline: si una pieza no tiene malla, el exportador
   la declina (`missing-geometry-store`, `undecoded-variant`,
   `malformed-*`) y la seccion imprime la clase y el detalle; pieza con
   pool sin triangulos exporta vertices solamente y las medidas que
   exigen triangulos se omiten con nota.

## Que NO detecta (negativos documentados)

- **Arbol de features / parametros / constraints**: los bytes no los
  exponen; solo hay tabla de contenedores y geometria teselada. Sin
  CATIA no hay forma de leer "que operacion cambio".
- **Geometria exacta (B-Rep)**: no se lee; la malla es la teselacion
  guardada (tolerancia de teselado acota el error). Caja/area/volumen
  son de la malla, y la distancia es entre vertices muestreados
  (Hausdorff aproximado), no exacta ni contra caras.
- **Un cuerpo por archivo**: el exportador L2 exporta la malla del
  store CATStdCont; piezas multi-body o productos con geometria en
  hijos no se desglosan aqui.
- **Modificar/crear**: el formato requiere CATIA (o el SDK/CAA); el
  parser es de solo lectura por diseno.

## Procedencia de las cifras (Par 1 y Par 2)

Los numeros de los dos pares siguientes se midieron en la maquina
**gallifrey** contra el corpus CATPart local de esa maquina (repo
povdoigt/SP-02); en esta maquina el corpus tiene otros tamanos de
archivo, asi que las cifras NO son re-derivables aqui. Para auditarlas
faltan las rutas completas de los archivos medidos y el sha256 de cada
uno; se anotaran cuando se recuperen de gallifrey (no se inventan).

## Par 1: mismo diseno, dos etapas (SP02_ALPHA vs SP02_BETA, catia_lucas)

`SP02_BETA5_SEPA2_PRINCIPALE.CATPart`, mismo nombre en dos directorios
de etapa del repo povdoigt/SP-02:

    == 1. archivo ==
      -> tamano: A=783428  B=763154
      -> sha256: A='9d3a36ca...'  B='abfd9e0d...'
         version: A='V5R19SP0HF0'  B='V5R19SP0HF0'
         document_name: A=B='SP02_BETA5_SEPA2_PRINCIPALE.CATPart'
    == 2. contenedores ==
      registros: A=10  B=10 ; agregados/quitados: (ninguno)
      cambiado : 10/10 GUIDs (resalvado)
    == 3. geometria (malla L2) ==
      [A] vertices=2461 triangulos=4954
          bbox=[-42,-42,-49.6]..[42,42,6.2]  area=38725.32  volumen=101950.79 (malla cerrada)
      [B] vertices=1175 triangulos=2382
          bbox=[-42,-41.57,-49.6]..[42,41.57,6.2]  area=39212.02  volumen=99931.53 (malla cerrada)
      -> vertex_count, triangle_count, area, signed_volume: cambian
      distancia aproximada (fuerza bruta numpy, muestra<=2000):
        A->B: max=5.594  media=1.059
        B->A: max=4.187  media=0.428

Lectura: mismo objeto (caja y volumen casi iguales), version intermedia
con teselacion mas fina en A y una variante geometrica acotada (max
A->B ~5.6 unidades) — exactamente lo que una revision de diseno produce.

## Par 2: piezas distintas (PRINCIPALE vs PALQUE-RETENUE)

    == 1. archivo ==
      -> tamano: A=783428  B=406842
      -> document_name: A='..._PRINCIPALE.CATPart'  B='..._PALQUE-RETENUE.CATPart'
    == 3. geometria (malla L2) ==
      [A] vertices=2461 triangulos=4954  area=38725.32  volumen=101950.79
      [B] vertices=544  triangulos=1128  area=6008.95   volumen=8030.22
      distancia aproximada: A->B max=57.69 media=28.91 ; B->A max=7.29 media=2.96

Lectura: la distancia asimetrica distingue "pieza contenida dentro de
otra" (B->A max ~7.3) de "regiones sin correspondencia" (A->B max ~57.7).

## Declinacion observada en corpus (via catpart-history/productos)

Los productos y archivos sin store se registran con `geometry:null` y
su clase de error (ver `catpart-history`); el diff imprime esa clase por
seccion en lugar de fallar.

## Costo

Ambos pares corren en <1 s por diff (venv con numpy, sin scipy). El
test minimo (`tests/test_catpart_diff.py`) verifica que diff de un
archivo consigo mismo (fixture sintetico) reporta cero cambios en las
tres secciones.

Rama: `fleet/d1-catpart-diff`. No toca `fitness/` ni `src/`.
