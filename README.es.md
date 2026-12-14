<div align="center">

# catpart-parser

**Lee archivos `.CATPart` y `.CATProduct` de CATIA V5 sin CATIA.**

Un parser open source para el formato binario propietario de CATIA V5 de
Dassault Systèmes, construido con ingeniería inversa dirigida por evidencia:
una implementación de referencia en Python y un port Rust → WebAssembly que
corre en tu navegador.

[![CI](https://github.com/MadManJohnSmith/catpart-parser/actions/workflows/ci.yml/badge.svg)](https://github.com/MadManJohnSmith/catpart-parser/actions/workflows/ci.yml)
[![L1 clean-parse (Dev)](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/MadManJohnSmith/catpart-parser/gh-pages/fitness-latest.json)](https://github.com/MadManJohnSmith/catpart-parser/blob/main/fitness/history.jsonl)
[![Licencia: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python ≥ 3.11](https://img.shields.io/badge/python-%E2%89%A53.11-blue.svg)](pyproject.toml)

[**Abrir el visor**](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html) ·
[Demo del submarino S42](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html?flatAssembly=assets/s42/assembly.json) ·
[Galería de exportaciones](https://madmanjohnsmith.github.io/catpart-parser/gallery.html) ·
[Sitio del proyecto](https://madmanjohnsmith.github.io/catpart-parser/) ·
[Docs del formato](docs/format/README.md) ·
[English](README.md)

</div>

![Vista de mallas del submarino TR-1700 S42 en el visor, renderizada con 756
archivos CATPart únicos alcanzables de la instantánea local; la cámara hace
un giro lateral corto](docs/readme-assets/viewer-demo.gif)

<sub>El submarino TR-1700 S42 en el visor del navegador: 756 mallas de piezas
únicas alcanzables, decodificadas en el cliente. Los archivos nunca salen de tu
máquina. El badge L1 es el titular de fitness (un titular por nivel, ADR-0001),
leído del endpoint de `gh-pages` y refrescado localmente por
`scripts/publish_fitness.py`, nunca en CI (ADR-0003). La serie de corridas
aceptadas de L1 y L2 vive en `fitness/history.jsonl` (append-only) y
`fitness-history.json`.</sub>

## Por qué

CATIA V5 guarda los modelos en un formato binario propietario y sin
documentar. Hoy las únicas formas de leer estos archivos son los
convertidores comerciales (de pago, código cerrado) o la automatización COM de
una instancia de CATIA en ejecución (requiere licencia de pago).

No existe ningún parser binario libre y open source. Este proyecto pretende
ser el primero completo, habilitando interoperabilidad, acceso de archivo y
herramientas para quien recibe archivos CATIA sin tener un puesto de CATIA.

## Resultados de un vistazo

Cada cifra se mide sobre un corpus público, lleva la fecha de su corrida y
enlaza a la evidencia comprometida que la respalda.

| Capacidad | Resultado | Medido | Evidencia |
|---|---|---|---|
| **L1** metadatos y contenedores (`catpart-inspect`) | **1,745/1,751** archivos Dev (99.66%) · held-out **73/73** | corrida `20261212T020324Z-9a461f`, 2026-12-12 | [docs del formato](docs/format/README.md) |
| **L2** exportación de mallas (`catpart-export`, PLY binario) | **1,280/1,381** piezas Dev (92.69%) · held-out **61/61** | corrida `20261212T020324Z-9a461f`, 2026-12-12 | [nota de la corrida](docs/evidence/2026-12-11-l2-full-xyz-run.md) |
| **L2** en piezas nunca vistas (held-out v2, 26 dueños) | **292/319 (91.54%)** | corrida `20261129T180334Z-7897bb`, 2026-11-29 | [held-out v2](docs/design/heldout-v2.md) |
| Paridad **Python ≡ Rust ≡ WASM** | Rust nativo **3,266/3,266**, WASM del navegador **1,442/1,442** piezas | `93760ce`, 2026-11-29 | [paridad](docs/evidence/2026-11-29-phase3-dup-pin-ablation.md#3-parity-on-the-full-corpus-agentvm2) |
| **L3** cobertura de constructos B-rep | **23/23** clases resueltas: 14 decodificadas · 3 negativas · 6 abiertas | cierre de Fase 7, 2026-11-18 | [cierre](docs/evidence/2026-11-18-phase7-close.md) |
| **Sólidos STEP exactos** (investigación, optativo) | **609/1,381** piezas Dev (44.10%) | N-401, 2026-12-13 | [progreso](docs/exact-step-progress.md) |
| **Fidelidad de caras CATIA** en TR-1700 (Issue #83) | **0/9** archivos STEP sobre el 50% de caras emparejadas (meta 5/9) | reevaluación wave-6, 2026-12-07 | [nota](docs/evidence/2026-12-07-issue83-wave6-reeval.md) |

**Cómo leer estas cifras**

- **L2 es un sanity gate, no fidelidad geométrica.** Pasar significa que la
  pieza produjo una malla manifold no vacía. 85 piezas Dev que pasan declinaron
  geometría y 740 dependen de la inferencia `dup-pin`; ver
  [Resultados en detalle](#resultados-en-detalle).
- **El STEP exacto es una vía de investigación aparte.** La tolerancia de
  volumen de Rule 3 es por pieza, así que pasar no implica una concordancia de
  volumen ajustada, y un sólido exacto no implica que sus caras coincidan con
  las de CATIA.
- **Los baselines nunca se mezclan.** El held-out legado es un solo
  repositorio; el held-out v2 son 319 piezas de repositorios nunca vistos,
  medidas una sola vez.

## Funcionalidades

| Herramienta | Qué hace |
|---|---|
| `catpart-inspect` | JSON schema-v1 de una pieza o producto: cabecera, inventario de contenedores, `document_name`, trailer |
| `catpart-export` | Geometría decodificada como malla PLY binaria más un JSON `export-summary-v1` con bloque `quality`; los fallos clasificados salen con código 1 y un `error_class` |
| `catpart-describe` | Una descripción estructurada del archivo: unidades, bbox/área/volumen, inventario de features y parámetros, instancias de ensamblaje, familias de superficies por grupo de caras y las incógnitas conocidas del formato |
| `catpart-diff` | JSON `version-diff-v1` entre dos archivos; `--sections` añade cambios de contenedores y distancia entre mallas |
| `catpart-rewrite` | Escritor de ida y vuelta v0: se niega a escribir cuando algún byte no está cubierto por un tramo documentado |
| `catpart-fitness` | El protocolo de fitness del corpus (ADR-0001), corrido desde la raíz del repositorio |
| [Visor de piezas](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html) | Arrastra un `.CATPart` al navegador: órbita/zoom, wireframe/sólido, panel de metadatos, overlay de curvas, sanity gate en el navegador y un aviso cuando una exportación es parcial o inferida |
| Visor de ensamblajes | Suelta un `.CATProduct` con su carpeta de piezas o `.zip`: transformaciones de instancia decodificadas, instanciado en GPU, vista explosionada y árbol de clasificación de 4 estados |

## Inicio rápido

Requiere Python ≥ 3.11. Sin instalación de CATIA ni licencia.

```console
$ pip install .
$ catpart-inspect model.CATPart              # mapa de contenedores y metadatos (JSON)
$ catpart-export model.CATPart -o mesh.ply   # malla + resumen de exportación (JSON)
$ catpart-describe model.CATPart             # una descripción legible del archivo
$ catpart-diff A.CATPart B.CATPart --json    # qué cambió entre dos versiones
```

Sin instalar nada: abre el
[visor del navegador](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html)
y suelta un archivo encima. Corre entero en WebAssembly; no se sube nada.

## Limitaciones

Son negativos documentados, cada uno registrado en un artefacto comprometido.
La declaración de alcance terminal está en
[ADR-0004](docs/adr/0004-terminal-state-web-viewer.md).

- **Geometría exacta o manufactura (B-rep, sólidos STEP AP203/AP214).** La
  salida predeterminada son triángulos. El STEP exacto es investigación
  optativa: el cierre de Fase 7 midió 0/1,442 sólidos exactos, dyn-125
  después 530/1,381 (38.38%) y N-401 609/1,381 (44.10%) con el contrato
  Rule 1 actual. La superficie STEP que se entrega es facetada (53/1,442) y no
  lleva estructura de producto ([progreso](docs/exact-step-progress.md),
  [ROADMAP](docs/ROADMAP.md), [notas de v1.0](docs/releases/v1.0.md)).
- **Metrología y tolerancias.** Pasar L2 certifica una malla manifold no
  vacía, nunca completitud de superficie ni distancia a la geometría real.
  85 piezas Dev que pasan declinaron geometría y 740 dependen de la inferencia
  `dup-pin`; solo dos piezas tienen una referencia externa válida. Revisa
  siempre el bloque `quality` y los avisos del resumen de exportación.
- **Archivos cuyo payload no lleva contenido mallable.** La Fase 4 cerró a
  nivel de bytes las familias de fallo: 128 stores sin pool llevan cero
  registros de facetas, 125 cabeceras sin localizador son inalcanzables por
  construcción y las coordenadas de elemento de la familia UV no están en el
  payload. Ninguna regla de decode puede exportar la geometría que el payload
  no contiene ([ROADMAP](docs/ROADMAP.md),
  [notas de v1.0](docs/releases/v1.0.md)).
- **Leer el titular L3 como geometría decodificada.** 23/23 es cobertura de
  constructos (14 decodificados, 3 negativos documentados, 6 abiertos
  documentados), no "todo decodificado". No existe una tasa de corpus agregada
  para L3, los techos de los seis abiertos son cotas, y las cuádricas de L3 se
  ajustan a los triángulos guardados por CATIA en vez de leerse como registros
  B-rep exactos ([claims L3](docs/evidence/data/br6-l3-claims.csv),
  [procedencia del vocabulario](docs/agents/br6-vocabulary-provenance.md)).
- **Archivos CATIA V5 R18, pre-R15 o R25+.** R18 pasa el 48.3%; los
  archivos sin marcador de versión (154 de 240 traen solo tokens V5R8–R14)
  pasan el 78.3%; R25–R32 son 5 piezas en Dev y la banda sin marcador es 0/7
  en held-out v2; R33–R35 no están probados porque no se encontró una fuente
  candidata ([held-out v2](docs/design/heldout-v2.md)).
- **Geometría del `.CATProduct` en sí.** Los products no llevan store de
  geometría (censo 0/382); el visor de ensamblajes resuelve estructura,
  colocación y transformaciones, no geometría de producto.
- **Colocaciones de instancia que el binario no puede atribuir.** Se
  clasifican `undecodable` y se muestran sin colocación, nunca enmascaradas
  como identidad ([oráculo W9](docs/evidence/2026-11-22-w9-step-assemblies.md)).
- **Como conversor de referencia.** Para la mayoría de las piezas no hay
  verdad de terreno; el visor es un inspector de decode parcial, no un visor
  CAD. Las cifras de arriba son tasas de sanidad, no de exactitud.

## Resultados en detalle

<details>
<summary><b>STEP exacto: tres marcadores, nunca combinados</b> (Dev 2026-12-13 · TR-1700 2026-12-07)</summary>

Estamos midiendo si la geometría decodificada de CATIA puede producir sólidos
STEP exactos y válidos en OCCT. Este trabajo es independiente de la
exportación de mallas facetadas que ya se entrega.

| Medida | Último resultado medido | Qué significa |
|---|---|---|
| Corpus Dev completo (1,381 piezas) | **609 exactas de 1,381 (44.10%)**, medidas el 2026-12-13 (N-401) con el contrato Rule 1 actual: 79 piezas ganadas y ninguna perdida frente a dyn-125, que midió 530/1,381 (38.38%) el 2026-12-09. Wave 5 histórica fue 502 (36.35%) con el contrato anterior. | Cifra actual de STEP exacto con la tolerancia de volumen aplicada por Rule 3 persistida por fila. Esa tolerancia es por pieza (máx. 8.617412), así que 389 filas exactas superan 1e-4 de error relativo de volumen y 45 filas exactas llevan una tolerancia aplicada mayor que 0.1: pasar no implica una concordancia de volumen ajustada ([nota N-401](docs/evidence/2026-12-13-n401-dev-rerun.md), [CSV de piezas](docs/evidence/data/n401-dev-parts.csv); antes [nota dyn-125](docs/evidence/2026-12-09-dyn-125-current-rule1-dev.md), [CSV de piezas](docs/evidence/data/dyn-125-dev-parts.csv)). La comparación con wave 5 es observacional, no causal. |
| Prueba optativa de record sets | Prueba histórica y acotada: la corrida dyn-81 registró **92/92 candidatos + 2 controles** pasando las reglas 1–3; 984 caras emitidas en 94 filas ([nota](docs/evidence/2026-12-08-dyn-81-record-set-exact.md), [CSV resumen](docs/evidence/data/dyn81-record-set-exact-summary.csv)). | No es una cifra de corpus: son 94 filas de record sets, no 94 piezas del corpus ni prueba de que cada record set sea un cuerpo CATIA. Es anterior a la corrección de Rule 1 y no se ha repetido. |
| TR-1700 / Issue #83 | **Último veredicto comprometido (reevaluación wave-6, dyn-51, 2026-12-07): 0/9 archivos STEP** superaron el 50% de caras del oráculo emparejadas (métricas estricta y half-cylinder). Half-cylinder emparejó **14,098/442,668 caras (3.18%)**. La meta es al menos 5/9 ([nota wave-6](docs/evidence/2026-12-07-issue83-wave6-reeval.md), [CSV resumen](docs/evidence/data/issue83-wave6-summary.csv)). | El veredicto es anterior a la corrección de Rule 1; repetirlo con el contrato actual sigue pendiente. Validar un sólido no implica emparejar sus caras con el oráculo. |

Las cuádricas de L3 (cilindros, conos, esferas) contadas como
"decodificadas" se reconocen a partir de la teselación, no se leen como
registros B-rep exactos; la línea base de 0/1,442 sólidos STEP exactos del
cierre de Fase 7 (2026-11-18) es histórica. Definiciones, cambios integrados
en `main` y próximos pasos están en la
[página de progreso de STEP exacto](docs/exact-step-progress.md).

</details>

<details>
<summary><b>Qué significa pasar L2: desglose de calidad</b> (Dev, 1,381 piezas)</summary>

En el árbol actual todo fallo L2 es una pieza **sin ninguna malla**: el propio
exporter rechaza cualquier registro que rompería el chequeo de manifold y
filtra los miembros degenerados, así que esos dos chequeos nunca fallan.
Pasar L2 significa por tanto "la pieza produjo una malla no vacía"; no mide
completitud ni distancia a la geometría real. Las clases son exclusivas (cada
pieza contada una vez). El estado L2 y las categorías de calidad vienen de la
corrida aceptada `20261212T020324Z-9a461f`; pérdida e inferencia vienen del
bloque `quality` del resumen de exportación sobre el mismo `src/`, la misma
definición que usa el aviso del visor.

| Clase | Piezas | Proporción |
|---|---:|---:|
| Pasa, `quality` complete: nada declinado ni inferido | 515 | 37.3% |
| Pasa, solo geometría declinada | 25 | 1.8% |
| Pasa, solo soldaduras inferidas `dup-pin` | 680 | 49.2% |
| Pasa, geometría declinada **y** soldaduras `dup-pin` | 60 | 4.3% |
| Falla, sin malla (`empty-mesh` 72, `missing-geometry-store` 19, `empty-geometry-store` 10) | 101 | 7.3% |
| **Total** | **1,381** | 100% |

Vistas solapadas de las mismas filas: 85 piezas que pasan declinaron
geometría (25 + 60) y 740 usan soldaduras `dup-pin` (680 + 60).

**Dos conteos, dos definiciones.** Las 85 son piezas cuyo bloque `quality`
nombra alguna unidad declinada, incluidos loops de entrada de curva sin
coordenadas y registros de ruta rechazados, que no tienen área medible. El
"121" anterior de la auditoría usaba otro conjunto de clases de warning
(contaba `unused-pool-vertices` y los `members-filtered` degenerados, que no
pierden superficie, y omitía los registros de ruta rechazados); la cifra
vigente de piezas declinadas es 85. `dup-pin` suelda un skip-slot de entrada
de curva al vértice escrito anterior; su propia evidencia lo cifra en 95.6%
sobre los loops verificables, y el 90.4% de los loops soldados no se puede
verificar ([análisis de curve-entry](docs/evidence/2026-11-12-curve-entry-analysis.md)).

**Referencias externas.** Solo dos referencias son la misma teselación que su
pieza (Audi R8, Ducati Motor). Con el decodificador actual ambas están
completas a menos de 1 mm: **área neta faltante 0.02% (Audi) y 0.00%
(Ducati)**. Esas cifras valen **solo para esas dos piezas**; en el resto del
corpus las 85 piezas de arriba declinaron geometría y las 82 piezas see-body
de W26/W28 (un solo repositorio) no tienen ningún oráculo. La distancia de
superficie nuestra→ref es p95 0.00026 / máx 0.00099 mm (Audi) y p95 0.000035 /
máx 0.00081 mm (Ducati); el máximo ref→nuestra es de 18.5 mm en Audi, en los
15 triángulos de la referencia que faltan en la exportación. Sin `dup-pin`
faltaría el **21.54% y el 6.56%**. Todos los triángulos que añade la soldadura
son triángulos exactos de la referencia (57,498/57,498 y 22,367/22,367; el
"73–77%" anterior era la clave de redondeo a 1 µm de W12, ver la
[Fase 4](docs/evidence/2026-11-29-phase4-fidelity-and-laws.md)). En todo el
corpus, la soldadura mueve L2 en una pieza (1,247 → 1,246, medido antes de
W28), pero aporta el 28.2% de los triángulos de las piezas dev que la usan y
625 de sus cascarones cerrados
([ablación de la Fase 3](docs/evidence/2026-11-29-phase3-dup-pin-ablation.md);
las cifras de 12–17% faltante publicadas antes se midieron sobre el árbol del
2026-11-22, antes de la ley 4-bit y de W26).

**Área declinada.** La geometría declinada se mide en mm² como `F_int`, una
cota superior del área faltante: 53 de 1,352 piezas Dev exportadas declinan
algo (de la auditoría del 2026-11-29; el informe de fitness actual no la
recalcula). Se publica como distribución, porque su cola contiene registros
mal leídos que el guard hizo bien en rechazar. Qué reglas de decodificación
cuentan como `law` (≥ 5 piezas adoptantes de ≥ 2 repositorios) y cuáles como
`candidate` queda registrado por regla, con los adoptantes medidos. Dodge
Challenger es un `invalid-oracle` y no se puntúa
([Fase 4](docs/evidence/2026-11-29-phase4-fidelity-and-laws.md)).

</details>

<details>
<summary><b>L2 por versión de CATIA</b> (Dev)</summary>

| Versión | Piezas | Pasan | % | Limpias | Solo declinada | Solo `dup-pin` | Declinada + `dup-pin` | Sin malla |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| R19–R21 | 948 | 932 | 98.3% | 238 | 3 | 631 | 60 | 16 |
| R15–R18 | 158 | 127 | 80.4% | 101 | 0 | 26 | 0 | 31 |
| Sin marcador CNEXTINFOS (154 traen tokens pre-R15 V5R8–R14) | 240 | 188 | 78.3% | 151 | 22 | 15 | 0 | 52 |
| R23–R24 | 30 | 28 | 93.3% | 22 | 0 | 6 | 0 | 2 |
| R25+ (R25, R26, R28, R32) | 5 | 5 | 100% | 3 | 0 | 2 | 0 | 0 |
| **Todas** | **1,381** | **1,280** | **92.69%** | **515** | **25** | **680** | **60** | **101** |

**Punto ciego de versiones:** las versiones modernas casi no están
representadas. R25–R32 suman **5 piezas (6 archivos) en Dev y ninguna en
held-out**, y **no hay cobertura de R33–R35** (V5-6R2023 en adelante). Dentro
de R15–R18, R18 sola pasa 14/29 (48.3%).

</details>

<details>
<summary><b>Dos baselines, nunca mezclados</b> (held-out legado y held-out v2)</summary>

| Baseline | Población | L1 | L2 | Corrida |
|---|---|---:|---:|---|
| **A, legado** | Dev 1,381 piezas; held-out 61 piezas, un solo repositorio (Motor-V6, R20/R21) | Dev 1,745/1,751; held-out 73/73 | Dev **1,249/1,381 (90.44%)**; held-out **57/61 (93.44%)** | `20261129T192008Z-6b280b` |
| **B, held-out v2** | 319 piezas nunca vistas, 26 dueños, congelado el 2026-11-29; 72 de ellas R25–R32 | 319/319 (por construcción: el censo excluyó los 3 de 783 candidatos que fallaron L1, una tasa L1 de censo de 780/783 = 99.62%) | **292/319 (91.54%)** | `20261129T180334Z-7897bb` (una vez, solo lectura) |

La cifra L2 held-out actual (61/61) es la misma población de un solo
repositorio que el baseline A (`Guilherme115/Motor-V6`, solo R20/R21, 61 de
1,442 piezas = 4.2%).

Baseline B por banda:

| Banda | Pasan L2 |
|---|---:|
| R25–R32 | 67/72 |
| R22–R24 | 29/29 |
| R19–R21 | 168/182 |
| R18 | 6/6 |
| R15–R17 | 19/20 |
| tokens pre-R15 | 3/3 |
| sin marcador | 0/7 |

Sus 27 fallas son 13 `empty-mesh`, 8 `empty-geometry-store`, 4
`missing-geometry-store` y **2 `not-manifold`**. Esa última clase no aparece en
ninguna fila del baseline A. De las 292 piezas que pasan, `quality` es
`complete` en 103, `inferred` en 166, `partial+inferred` en 20 y `partial` en 3.
El baseline B se midió una vez y no se cambió ningún código ni regla a partir
de sus resultados. R33–R35 siguen sin probar: no se encontró ninguna fuente
([held-out v2](docs/design/heldout-v2.md)). Los archivos del held-out v2, como
el corpus, se usan solo localmente; el repositorio y el sitio público llevan
sus metadatos (sha256, URL de origen, licencia) y ninguno de sus bytes.

</details>

<details>
<summary><b>Techo, ensamblajes y otras notas</b></summary>

- La población L2 es solo de piezas: los products muestreados no llevan stores
  de geometría (0/37, negativo documentado,
  [payloads de geometría](docs/evidence/2026-11-08-geometry-payloads.md)).
- De las 101 piezas Dev que fallan, 48 son negativos documentados: 44 solo
  contienen planos de referencia no acotados (no hay superficie que mallar) y
  4 son stubs que no son CATPart. El techo honesto de Dev con la definición
  actual es por tanto 1,333/1,381 = 96.52%, un techo medido, no un resultado,
  y el denominador no se redefine
  ([censo dyn-129](docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md),
  [negativo de planos de referencia](docs/evidence/2026-11-29-reference-plane-only.md)).
- La Fase 4 cerró el 2026-11-13 con la barra re-ajustada de 74.80% (barra
  original 80%); la barra se fijó en el techo medido de ese momento
  ([cierre](docs/evidence/2026-11-13-phase4-close.md)). La corrida aceptada del
  2026-12-12 sumó 31 pases Dev y 4 held-out, sin regresiones frente a la línea
  base del 2026-11-29.
- **Visor de ensamblajes.** Barra de Ensamblaje P4 cumplida sobre el conjunto
  de aceptación del 2026-11-16
  ([barra](docs/evidence/2026-11-14-p4-assembly-bar.md),
  [spec](docs/specs/phase6-assembly-viewer-spec.md)). Las transformaciones se
  decodifican como `[tx, ty, tz, qw, qx, qy, qz]` (f64le, cuaternión w-first).
  La vista del S42 muestra 756 mallas de piezas únicas alcanzables desde un
  paquete preparado; no reconstruye el árbol de ocurrencias CATProduct ni
  certifica la fidelidad de colocación.
- Las transformaciones no decodificables se clasifican como tales y las piezas
  no resueltas se preservan en el árbol de instancias. Contra el oráculo STEP
  del submarino ninguna instancia rotada se muestra como `identity` (corregido
  2026-11-29: identidades refutadas 3 → 0). Costo: 20 instancias de
  `MD-MTU-16V-652-MB81` pasaron de `identity` a `undecodable`, 17 de ellas
  hermanas cuya colocación STEP es identidad pero no se puede derivar de los
  bytes ([corrección W9](docs/evidence/2026-11-22-w9-step-assemblies.md)).
- **Detalle de paridad.** En todo el corpus (2026-11-29, `93760ce`), Python ≡
  Rust nativo cubre el resumen (igual al parsearlo), el PLY (byte-idéntico) y
  las clases de error; Python ≡ WASM cubre el resumen con el bloque `quality`,
  los buffers f32 de vértices y u32 de triángulos, y los colores nativos por
  triángulo en las 80 piezas que los tienen. La primera pasada encontró 6
  divergencias solo de resumen, corregidas antes de la segunda.

</details>

## Estado del proyecto

**Activo** ([ADR-0004](docs/adr/0004-terminal-state-web-viewer.md), enmendado
el 2026-11-29). El plan por fases cerró en `v1.0` (2026-11-18) y esas fases
siguen cerradas; el decoder y el visor del navegador siguen en mantenimiento
activo, y el STEP exacto es una vía de investigación optativa. Las cifras
reportadas llevan su fecha de corrida y su árbol. La recuperación del árbol de
operaciones, los parámetros editables y el B-rep exacto quedan fuera del
alcance del plan cerrado.

| Nivel / Fase | Entregable | Estado |
|---|---|---|
| L0 | Corpus público + triage a nivel de bytes con evidencia reproducible | hecho (Fases 0/1) |
| L1 | Mapa de contenedores/secciones, metadatos, inventario de contenedores, nombres | hecho (Fase 3, 2026-11-08) |
| L2 | Mallas renderizables; **STEP facetado (malla triangular, no B-rep exacto)** | hecho (Fase 4, 2026-11-13); hoy 1,280/1,381 Dev |
| Fase 5 | Visor de piezas: parseo de `.CATPart` en WebAssembly en el cliente, render WebGL | hecho (2026-11-14) |
| Fase 6 | Visor de ensamblajes: parseo de `.CATProduct` en el cliente, instanciado, colocación 3D | hecho (2026-11-16) |
| L3 | Constructos B-rep: grafo topológico + **STEP facetado (no B-rep exacto)** | hecho (Fase 7, 2026-11-18): 14 decodificados · 3 negativos · 6 abiertos |

<details>
<summary>Progreso spec por spec</summary>

El estado autoritativo por ticket vive en el
[issue tracker](https://github.com/MadManJohnSmith/catpart-parser/issues).

| Spec | Alcance | Estado |
|---|---|---|
| A — tooling y CI ([#8](https://github.com/MadManJohnSmith/catpart-parser/issues/8)) | esqueleto del paquete, CLI, generador de fixtures, runner de fitness, GitHub Actions, gh-pages | 6/6 hecho (2026-11-09) |
| B — inferencia de formato ([#9](https://github.com/MadManJohnSmith/catpart-parser/issues/9)) | tabla de contenedores y trailer, semántica de cabecera/cola, payload blocks, CGMGeom/CATCGRCont, R19 vs R21, doc de formato v1 | 6/6 hecho (2026-11-09) |
| C — parser L1 ([#10](https://github.com/MadManJohnSmith/catpart-parser/issues/10)) | schema v1 + baseline, árbol de features, nombres/unidades, aceptación, publicación | 5/5 hecho (Fase 3, 2026-11-08) |
| D — geometría L2 ([#28](https://github.com/MadManJohnSmith/catpart-parser/issues/28)) | navegación de stores, vertex pool, semántica de primitivas, CLI de exportación, fitness L2, grind hasta la barra | 6/6 hecho (Fase 4, 2026-11-13; ahora 92.69% tras el fallback see-body de coordenadas XYZ completas, además de los fixes post-v1.0, la ley de facetas 4-bit, W26 y W28) |
| E — visor WASM ([#39](https://github.com/MadManJohnSmith/catpart-parser/issues/39)) | toolchain Rust, port L1/L2 + arnés de fidelidad, decode composite, límite WASM + shell del visor, reproducción en el navegador, publicación | 7/7 hecho (Fase 5, 2026-11-14) |
| F — ensamblajes ([#45](https://github.com/MadManJohnSmith/catpart-parser/issues/45)) | censo de products, ley de emparejamiento, transformaciones y binding de instancias, núcleo de producto en WASM, ingesta multi-archivo, colocación 3D, UI + árbol de clasificación, aceptación headless con Playwright | 12/12 hecho (Fase 6, 2026-11-16) |
| G — B-rep ([#47](https://github.com/MadManJohnSmith/catpart-parser/issues/47)) | vocabulario de constructos B-rep, decode por constructo, grafo topológico + STEP facetado (no B-rep exacto), cierre L3 | 6/6 hecho (Fase 7, 2026-11-18) |

</details>

## Arquitectura

Dos implementaciones se mantienen en sincronía mediante el arnés de
fidelidad: la referencia en Python (`src/catpart/`) y el port Rust → WASM
(`port/`) que alimenta al visor del navegador. Los cambios al decodificador de
geometría entran en ambas, con paridad en verde.

| Ruta | Contenido |
|---|---|
| `src/catpart/` | Implementación de referencia en Python y las herramientas de línea de comandos `catpart-*` |
| `port/` | Port Rust → WASM que alimenta al visor del navegador (toolchain fijado en `port/rust-toolchain.toml`) |
| `site/` | Sitio del proyecto, páginas de evidencia y visor del navegador, publicados en la rama `gh-pages` |
| `docs/` | Docs de formato, ROADMAP, ADRs, specs, notas de evidencia fechadas |
| `fitness/` | `history.jsonl` + reportes por corrida (append-only) |
| `manifests/` | CSV del manifest del corpus (solo metadatos, sin bytes del corpus) |
| `scripts/` | Scripts de triage, publicación de fitness, runners de aceptación, `check.sh` |
| `tests/` | Suite de tests de Python (sin corpus en CI) |

<details>
<summary>Diagrama del pipeline de ensamblajes</summary>

```mermaid
flowchart TD
    subgraph Ingestion["1. Multi-File Ingestion (Browser)"]
        ZIP[".zip archive"] --> CAT["Virtual File Catalog"]
        DIR["Folder drop"] --> CAT
        FILES[".CATProduct + .CATParts"] --> CAT
    end

    subgraph RustWasm["2. Rust WASM Pipeline (port/src/product)"]
        PROD[".CATProduct binary"] --> FRAME["Framing & Pool Scanner\n(fe 7c 02 scanner)"]
        FRAME --> PAIR["Pairing Engine\n(PartNumber, InstanceName)"]
        PROD --> TRANS["Transform Decoders\n(129B / 81B / R15 records)"]
        TRANS --> BIND["Binding Engine\n(sequential 1:1 / proxy)"]
        PAIR --> WASM["WASM Boundary\n(decode_product_structure)"]
        BIND --> WASM
    end

    subgraph ViewerScene["3. In-Browser 3D Scene Graph (Three.js)"]
        CAT --> STEM["Case-Normalized Stem Matcher"]
        WASM --> STEM
        STEM --> CACHE["Geometry Cache\n(Unique Part Allocation)"]
        CACHE --> INST["3D Instancing Nodes\n(Shared GPU Buffers)"]
        INST --> EXP["Exploded View Transform"]
        EXP --> CANVAS["WebGL Canvas Scene"]
    end

    subgraph Classification["4. UI Tree & Anti-Masking Invariant"]
        STEM --> CLAS{"Instance Status"}
        CLAS -->|Uploaded + Decoded Transform| PLACED["Placed (Spatial T)"]
        CLAS -->|Uploaded + No _Position| IDENT["Identity (Origin Default)"]
        CLAS -->|Part Not Uploaded| UNRES["Unresolved Part (Preserved in Tree)"]
        CLAS -->|Undecodable Transform| UNDEC["Undecodable (Classified, NOT Origin)"]
        PLACED --> TREE["Assembly Tree & 4-State Tallies"]
        IDENT --> TREE
        UNRES --> TREE
        UNDEC --> TREE
    end
```

</details>

## Método

- **Dirigido por corpus.** El fitness es la proporción del corpus que parsea
  limpiamente (L1), más la proporción de sanidad geométrica L2 de las piezas
  cuya exportación es sana (malla manifold no vacía, bounding box finito; el
  volumen cerrado donde se espera se reporta como componente, no como
  compuerta). Las métricas solo se mueven con una corrida de fitness aceptada
  bajo la regla no-regret (ADR-0001).
- **Dirigido por evidencia.** Cada afirmación estructural está atada a rangos
  de bytes concretos y digests de archivo. Los hallazgos negativos también se
  registran, como notas de evidencia fechadas con sus CSVs.
- **Ingeniería inversa solo para interoperabilidad.** Documentamos estructuras
  observadas; no se redistribuye código propietario. Ver [Legal](#legal).

## Desarrollo

```console
$ python -m venv .venv && .venv/bin/pip install -e '.[test,lint]'
$ scripts/check.sh    # ruff fijado + pytest + la suite cargo de port/ (espejo de CI)
```

El corpus nunca se commitea, descarga ni cachea: CI corre sin fixtures
(ADR-0003), y las corridas reales de fitness suceden localmente en la máquina
que tiene `corpus/` y después publican a `gh-pages`.

El trabajo se lleva en [GitHub Issues](https://github.com/MadManJohnSmith/catpart-parser/issues)
con las etiquetas de triage de [docs/agents/triage-labels.md](docs/agents/triage-labels.md).
Los pull requests a `main` pasan por los checks de CI requeridos, incluidas las
reglas de [rutas protegidas](docs/agents/protected-paths.txt) para ADRs
congelados, manifests y evidencia append-only. Los agentes que trabajan en el
repositorio siguen [AGENTS.md](AGENTS.md). Los términos del dominio están en
[GLOSSARY.md](GLOSSARY.md).

## Documentación

| Documento | Contenido |
|---|---|
| [docs/format/README.md](docs/format/README.md) | La documentación del formato `.CATPart`/`.CATProduct` obtenida por ingeniería inversa |
| [docs/exact-step-progress.md](docs/exact-step-progress.md) | Guía actual de la vía de investigación de STEP exacto |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Plan fase por fase y bloques de estado |
| [docs/adr/](docs/adr/) | Registros de decisiones de arquitectura (protocolo de fitness, parser Python-first, corridas locales de fitness, visor web y cierre en v1.0, y decisiones de métrica posteriores) |
| [docs/specs/](docs/specs/) | Autoridades de diseño por fase (visor, visor de ensamblajes) |
| [docs/evidence/](docs/evidence/) | Notas de evidencia fechadas + CSVs de claims detrás de cada cifra titular |
| [docs/corpus-report.md](docs/corpus-report.md) | El corpus público: composición y resumen de triage |
| [docs/research/format-landscape.md](docs/research/format-landscape.md) | Estudio de los lectores de CATIA existentes |
| [docs/releases/v1.0.md](docs/releases/v1.0.md) | Notas de la versión v1.0 y sus declaraciones de alcance |

## Legal

Ingeniería inversa de un formato de archivo para interoperabilidad. Este
proyecto no redistribuye código de Dassault ni usa especificaciones filtradas.
La documentación del formato producida aquí se deriva de observar archivos
reales y el comportamiento documentado de herramientas. CATIA es una marca de
Dassault Systèmes SE; este proyecto no está afiliado ni respaldado por Dassault
Systèmes.

## Licencia

[Apache-2.0](LICENSE), elegida por su concesión explícita de patentes.
