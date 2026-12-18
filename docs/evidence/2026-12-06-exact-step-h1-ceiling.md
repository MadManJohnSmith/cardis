# H1 census, techo `dev` y ratio TR-1700 (cp-03, 2026-12-06)

Auditoría H1 ("un record de facetas = una cara de CATIA") sobre el split
`dev`, censo de componentes cerrados dentro de partes abiertas y
cross-check contra el oráculo STEP CATIA de TR-1700. La métrica que
alimenta es
[`docs/agents/exact-step-coding-plan-2026-12-06.md`](../agents/archive/exact-step-coding-plan-2026-12-06.md)
§1.

Datos comprometidos:
[`exact-step-h1-by-marker.csv`](data/exact-step-h1-by-marker.csv),
[`exact-step-h1-ceiling.csv`](data/exact-step-h1-ceiling.csv) y
[`exact-step-h1-tr1700-ratio.csv`](data/exact-step-h1-tr1700-ratio.csv).
Toda cifra de esta nota es una celda de esos CSVs o aritmética sobre sus
celdas (medianas, cuartiles y bandas del ratio); la higiene de los CSVs la
verifica
[`scripts/triage/check_exact_step_h1_csvs.py`](../../scripts/triage/check_exact_step_h1_csvs.py)
y la aritmética de totales
[`tests/test_exact_step_h1_census.py`](../../tests/test_exact_step_h1_census.py).

## Reproducción

`gallifrey`, una parte a la vez (streaming), solo `split == "dev"` de
`manifests/corpus-manifest.csv` y los `.CATPart` de TR-1700 en `w9-sub`:

```bash
.venv/bin/python scripts/triage/exact_step_h1_census.py
```

Salida runtime (nunca comprometida):
`~/.local/state/catpart-parser/exact-step/h1_dev_census.jsonl`. Fixture
sintético: `.venv/bin/python scripts/triage/exact_step_h1_census.py
--selftest`. Higiene: `.venv/bin/python
scripts/triage/check_exact_step_h1_csvs.py` (con `--selftest`).

Por parte y en una sola pasada: `export_mesh_with_faces(data)` (cp-02),
ajuste de cada `FaceGroup` con `fit_plane_group` y, si falla,
`fit_cylinder_group` (cp-04), separación de componentes cerrados con
`extract_closed_components` y presencia de los marcadores de bytes
`a5 03 34` / `E5 0xe7` / `33 37`. El ajuste cilíndrico corre sobre como
máximo 48 puntos únicos (stride determinista de triángulos) para acotar el
coste del LM; el ajuste de plano y las guardas de tolerancia no cambian.

## Auditoría H1 por marcador

`bucket` es la familia del record que produjo el `FaceGroup`
(`source_marker`; `segmented` = id sin metadato de record; `5-byte` = los
marcadores de 2 primitivas de cabecera extendida). `plane` / `cylinder` /
`unfit` son el resultado del ajuste; `stored_normal` cuenta grupos con
normal almacenada y `decoded` cuántos de esos planos se confirmaron
`decoded` (normal almacenada reproducida dentro del presupuesto).

| bucket | parts | groups | triangles | plane | cylinder | unfit | plane_pct | cylinder_pct | unfit_pct | stored_normal | decoded | stored_normal_pct | decoded_pct |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0x4c | 395 | 3250 | 60378 | 3247 | 2 | 1 | 99.91 | 0.06 | 0.03 | 3250 | 3194 | 100.00 | 98.28 |
| 0x4a | 840 | 42216 | 143067 | 42214 | 2 | 0 | 100.00 | 0.00 | 0.00 | 42216 | 40585 | 100.00 | 96.14 |
| 0x49 | 101 | 270143 | 272910 | 270143 | 0 | 0 | 100.00 | 0.00 | 0.00 | 270143 | 268163 | 100.00 | 99.27 |
| 0x42 | 893 | 64042 | 1337764 | 3509 | 48725 | 11808 | 5.48 | 76.08 | 18.44 | 0 | 0 | 0.00 | 0.00 |
| 0x47 | 450 | 17095 | 4565981 | 37 | 3319 | 13739 | 0.22 | 19.42 | 80.37 | 0 | 0 | 0.00 | 0.00 |
| 0x4f | 668 | 4804 | 721169 | 4783 | 2 | 19 | 99.56 | 0.04 | 0.40 | 4804 | 4439 | 100.00 | 92.40 |
| 0x41 | 211 | 5317 | 39585 | 2238 | 424 | 2655 | 42.09 | 7.97 | 49.93 | 0 | 0 | 0.00 | 0.00 |
| 0x44 | 94 | 665 | 8553 | 27 | 190 | 448 | 4.06 | 28.57 | 67.37 | 0 | 0 | 0.00 | 0.00 |
| 5-byte | 734 | 26450 | 1902812 | 6766 | 3242 | 16442 | 25.58 | 12.26 | 62.16 | 5893 | 5528 | 22.28 | 93.81 |
| seebody_0x51 | 82 | 769 | 7427 | 769 | 0 | 0 | 100.00 | 0.00 | 0.00 | 0 | 0 | 0.00 | 0.00 |
| seebody_0x50 | 68 | 917 | 34096 | 33 | 677 | 207 | 3.60 | 73.83 | 22.57 | 0 | 0 | 0.00 | 0.00 |
| segmented | 48 | 1763 | 459203 | 112 | 403 | 1248 | 6.35 | 22.86 | 70.79 | 0 | 0 | 0.00 | 0.00 |
| otros | 0 | 0 | 0 | 0 | 0 | 0 | 0.00 | 0.00 | 0.00 | 0 | 0 | 0.00 | 0.00 |
| TOTAL | 4584 | 437431 | 9552945 | 333878 | 56986 | 46567 | 76.33 | 13.03 | 10.65 | 326306 | 321909 | 74.60 | 98.65 |

Lectura H1: en los marcadores que el decodificador lee como records
`0x4c`/`0x4a`/`0x49`/`0x4f` casi todo grupo es un plano exacto y, cuando
hay normal almacenada, se confirma `decoded` en la gran mayoría. Los
marcadores de tiras (`0x42`) y cabecera extendida (`0x47`, `5-byte`)
concentran los cilindros y, sobre todo, los no ajustados: son la cola que
cp-05 (cono/esfera/toro/B-spline) y el sub-split de record deben atacar.

## Techo `dev` pre-registrado

Esta tabla es la **predicción pre-registrada** del techo alcanzable por el
emisor exacto, que todavía no ha corrido sobre el corpus (hoy
0/1,436 sólidos STEP exactos). La regla de clasificación quedó fijada en
el script antes de la corrida completa: por cada parte con al menos un
shell cerrado, se mira el conjunto de `FaceGroup` que pertenecen a sus
componentes cerrados y se clasifica la parte como `planar_only` (todas
planas), `planar_cyl` (planas o cilíndricas, con ≥1 cilindro),
`unfit_with_bspline_bytes` (queda alguna no ajustada y la parte lleva
bytes `a5 03 34` o `E5 0xe7`) o `unfit_other` (queda alguna no ajustada
sin esos bytes). `dev_closed` son partes de malla cerrada; 
`dev_open_rescued_components` son partes abiertas que aportan al menos un
componente cerrado; `dev_total` es su suma.

| row | parts | parts_with_closed_shell | planar_only | planar_cyl | unfit_with_bspline_bytes | unfit_other | unfit_with_a5_03_34 | unfit_with_e5_e7 | unfit_with_33_37 | closed_shells |
|---|---|---|---|---|---|---|---|---|---|---|
| dev_parts_scanned | 1381 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| dev_export_errors | 29 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| dev_closed | 924 | 924 | 88 | 376 | 165 | 295 | 42 | 123 | 436 | 1687 |
| dev_open_rescued_components | 68 | 68 | 4 | 9 | 41 | 14 | 10 | 31 | 54 | 307 |
| dev_total | 992 | 992 | 92 | 385 | 206 | 309 | 52 | 154 | 490 | 1994 |

Predicción: de las 992 partes `dev` con al menos un shell cerrado, 92 son
`100% PLANE`, 385 son `PLANE + CYLINDRICAL_SURFACE`, y 515 tienen caras
restantes no ajustadas (206 con bytes `a5 03 34`/`E5 0xe7` presentes, 309
sin ellos); 490 de las 992 llevan además el par `33 37`. Es decir, el
techo del emisor solo-planos/planos+cilindros con las caras actuales es
477/992 partes, y el resto depende de cp-05 y del sub-split de records.

### Rescate de partes abiertas

De las partes `dev` con malla abierta, 68 aportan al menos un componente
cerrado rescatable (sólido cerrado con hoja datum abierta u otra hoja no
manifold adjunta), sumando 307 shells cerrados adicionales. Con
`extract_closed_components` la conexión es por arista compartida: una
hoja pegada solo por un vértice no arrastra al cuerpo cerrado, y los
componentes abiertos o no manifold se descartan y se contabilizan aparte.
Esto añade 68 partes a las 924 cerradas, no las reemplaza.

## Cross-check TR-1700 contra el oráculo CATIA

Para cada fila de
[`catia-step-oracle-join.csv`](data/catia-step-oracle-join.csv) cuyo
producto resuelve a uno o más `.CATPart` de `w9-sub`, se compara el número
de `FaceGroup` con `provenance == "record"` de nuestro decodificador con
el `n_faces` nativo de CATIA del STEP. `status` distingue `ok` (todos los
CATPart resueltos y decodificados), `partial`, `decode-failed` y
`missing`; `ratio = n_facegroups_record / n_faces_oracle` y `within_10pct`
marca `|ratio - 1| <= 0.10`.

Resumen sobre las 709 filas `ok` (aritmética sobre celdas del CSV):
**mediana 0.537415**, **Q1 0.204545**, **Q3 1.0**, **IQR 0.795455**, y
**247/709 (34.84%) dentro de ±10%**. 156 filas tienen ratio exactamente
1.0, 322 tienen ratio ≥ 0.9, 368 ratio ≤ 0.6, 72 ratio > 1.1 y 10 ratio
0. La suma de caras del oráculo es 433380 frente a 177899 grupos nuestro
(ratio agregado 0.4105).

Mediana por STEP (aritmética sobre las filas del CSV):

| step_file | filas ok | mediana del ratio | filas ratio = 1 |
|---|---|---|---|
| BW-Flooding-compartment-sup | 4 | 0.776841 | 1 |
| BW-section-bow | 66 | 1.013709 | 11 |
| MD-Compart-02A-mtu | 10 | 0.015625 | 0 |
| MD-Control-power-room | 151 | 0.204545 | 37 |
| MD-MTU-16V-652-MB81 | 179 | 1.0 | 78 |
| MD-Medio-Stern | 209 | 0.225 | 17 |
| MD-swbd-panel-0A1w | 33 | 0.204545 | 5 |
| VM-vela-Mast | 30 | 1.0 | 4 |
| submarine-Tr-1700-S42-vela-Mast | 27 | 0.99403 | 3 |

Interpretación acotada: la banda alta (ratio ≥ 0.9) es consistente con
H1 1:1. La banda baja no distingue entre las explicaciones conocidas:
CATIA suele partir un cilindro 360° en dos caras de 180° (el oráculo de
cp-01 cuenta ambos lados: 18700 caras 360° de una sola cara y 12142
grupos de dos caras de 180° en los nueve STEP), un record nuestro puede
cubrir varias caras CATIA o faltar caras que el TESELADO no produce, y
algunas filas mapean un producto de ensamblaje a un CATPart que no agota
el contexto de instancia. El ratio por sí solo no separa esas causas; es
un cross-check de orden de magnitud, no un emparejador cara-a-cara (eso es
cp-10).

## Qué NO discrimina cada detector

- **`marker_bucket`** no discrimina geometría: un marcador nombra la
  familia del record, no la superficie; dos records del mismo marcador
  pueden ser plano y cilindro. `segmented` es un id por isla de mesh, no
  una cara.
- **`fit_plane_group`** no discrimina un plano real de un parche de
  teselación plano de una superficie curva (una tira estrecha de
  cilindro es casi plana). `decoded` solo significa que la normal
  almacenada se reprodujo dentro del presupuesto, no que la cara
  coincida con una cara de CATIA.
- **`fit_cylinder_group`** (muestreado a 48 puntos) no discrimina un
  cilindro de un cono/esfera/toro: esos caen todos en `unfit`, que es una
  cota inferior de candidatos, no una taxonomía. Un fallo de ajuste
  puede ser artefacto del muestreo; un éxito sobre la muestra no está
  verificado sobre todos los puntos del grupo.
- **`byte_markers`** mide presencia, no validez: no discrimina un record
  `a5 03 34` / `E5 0xe7` evaluable de una secuencia de bytes casual, ni
  un registro `33 37` real de dos bytes `0x33 0x37` de cualquier otro
  payload. Es un filtro para tickets de seguimiento, nunca un conteo de
  caras.
- **`extract_closed_components`** no discrimina un sólido real de un
  void cerrado o de una cáscara teselada cerrada sin validez OCCT;
  `closed_shells` es topología de malla (cerrada, manifold, orientada),
  no un sólido STEP validado. Tampoco decide el `same_sense` de la
  superficie.
- **El ratio TR-1700** no discrimina caras partidas por CATIA
  (180°/180°), records caídos o fusionados, ni contexto de instancia: solo
  compara cardinalidades por producto. No sustituye al matcher de cp-10.

## Estado

Censo completo sobre 1381 partes `dev` (29 errores de export) con CSVs
comprometidos y tests CI-safe. El siguiente paso es cp-05 (cuádricas y
B-spline) sobre la cola `unfit`, y `record-subsplit` donde el grupo no
ajusta y hay arista interna > 15°.
