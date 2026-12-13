# catpart-parser

Un parser open source para archivos de pieza y producto de **CATIA V5** de
Dassault Systèmes (`.CATPart`, `.CATProduct`) — leyendo el formato binario
directamente, **sin necesidad de una instalación de CATIA**.

[![CI](https://github.com/MadManJohnSmith/catpart-parser/actions/workflows/ci.yml/badge.svg)](https://github.com/MadManJohnSmith/catpart-parser/actions/workflows/ci.yml)
[![L1 clean-parse (Dev)](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/MadManJohnSmith/catpart-parser/gh-pages/fitness-latest.json)](https://github.com/MadManJohnSmith/catpart-parser/blob/main/fitness/history.jsonl)

**Pruébalo en vivo** — corre entero en tu navegador (WebAssembly; los archivos
nunca salen de la máquina): arrastra un `.CATPart` — o un `.CATProduct` con su
carpeta de piezas / `.zip` — sobre el
[visor](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html).
Para abrir directamente la vista alojada de mallas del TR-1700 S42, usa
[Ver el submarino S42](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html?flatAssembly=assets/s42/assembly.json).
Más ejemplos de salida decodificada en la
[galería de exportaciones](https://madmanjohnsmith.github.io/catpart-parser/gallery.html).

![Vista de mallas del submarino TR-1700 S42 en el visor, renderizada con 756
archivos CATPart únicos alcanzables de la instantánea local; la cámara hace
un giro lateral corto](docs/readme-assets/viewer-demo.gif)

El badge L1 es el titular de fitness (un titular por nivel, ADR-0001), leído
del endpoint de `gh-pages` y refrescado localmente por
`scripts/publish_fitness.py` — nunca en CI (ADR-0003). La serie de
corridas aceptadas de L1 y L2 vive en `fitness/history.jsonl` (append-only) y
`fitness-history.json`.

## Por qué

CATIA V5 guarda los modelos en un formato binario propietario y sin
documentar. Hoy las únicas formas de leer estos archivos son:

- Convertidores comerciales (de pago, código cerrado).
- Automatización COM de una instancia de CATIA en ejecución (requiere
  licencia de pago).

No existe ningún parser binario libre y open source. Este proyecto pretende
ser el primero completo, habilitando interoperabilidad, acceso de archivo y
tooling para quien recibe archivos CATIA sin tener un puesto de CATIA.

## Qué funciona hoy

| Capacidad | Resultado | Evidencia |
|---|---|---|
| **L1 — metadatos y contenedores** (`catpart-inspect`) | 99.66% Dev (1,745/1,751), 100% held-out (73/73) — Fase 3 cerrada 2026-11-08 | [ROADMAP](docs/ROADMAP.md), [docs de formato](docs/format/README.md) |
| **L2 — exportación de mallas** (`catpart-export` → PLY binario) | **92.69% Dev (1,280/1,381)** producen una **malla manifold no vacía**; held-out **61/61 (100%)** en un solo repositorio (`Guilherme115/Motor-V6`, solo R20/R21, 61 de 1,442 piezas = 4.2%). Corrida aceptada `20261212T020324Z-9a461f` (2026-12-12): +31 pases Dev y +4 held-out, sin regresiones frente a la línea base del 2026-11-29. La Fase 4 cerró el 2026-11-13 con la barra re-ajustada de 74.80% (barra original 80%). **L2 es un sanity gate, no fidelidad geométrica** — ver el desglose abajo. | [evidencia de la corrida](docs/evidence/2026-12-11-l2-full-xyz-run.md), [cierre](docs/evidence/2026-11-13-phase4-close.md), [auditoría de honestidad](docs/evidence/audit-honesty.md) |
| **Visor de piezas** (WASM, en el navegador) | Paridad en todo el corpus sobre el decodificador actual (2026-11-29, `93760ce`): Python ≡ Rust nativo **3,266/3,266** (resumen igual al parsearlo, PLY byte-idéntico, clases de error); Python ≡ el bundle WASM publicado **1,442/1,442** piezas (resumen con el bloque `quality`, buffers f32 de vértices y u32 de triángulos, y colores nativos por triángulo en las 80 piezas que los tienen). La primera pasada encontró 6 divergencias solo de resumen (un contador de split-skips y dos huecos de serialización WASM), corregidas antes de la segunda. | [paridad de la Fase 3](docs/evidence/2026-11-29-phase3-dup-pin-ablation.md#3-parity-on-the-full-corpus-agentvm2) |
| **Visor de ensamblajes** (`.CATProduct`, multi-archivo) | Ingesta por arrastre de carpeta/`.zip`, transformaciones decodificadas `[tx, ty, tz, qw, qx, qy, qz]` (f64le, cuaternión w-first), render instanciado en GPU, vista explosionada, árbol de clasificación de 4 estados; Barra de Ensamblaje P4 cumplida sobre el conjunto de aceptación del 2026-11-16. **Vista de mallas del submarino TR-1700 S42:** usa el enlace directo en Main o abre el visor web y pulsa **Open S42 submarine mesh preview**; el navegador descarga el paquete de mallas preparado desde el sitio. Si tienes tu propia copia, también puedes elegir la carpeta `Submarine-Tr-1700-S42-Catia`. Muestra 756 mallas de piezas alcanzables; no reconstruye el árbol de ocurrencias CATProduct ni certifica la fidelidad de colocación. **Corregido 2026-11-29:** las 3 instancias que el oráculo STEP del submarino rota (`MD-escape-mtu-B2YR`, `MD-base-motor-01` ×2) se mostraban como `identity`; un cuerpo compartido con rotación que no se puede atribuir ahora decodifica `undecodable` (identidades refutadas por el STEP 3 → 0; 17 instancias hermanas en los mismos documentos también pasan a `undecodable`, porque su identidad no se podía derivar de los bytes). | [visor](site/viewer/viewer.html), [spec](docs/specs/phase6-assembly-viewer-spec.md), [barra](docs/evidence/2026-11-14-p4-assembly-bar.md), [oráculo W9](docs/evidence/2026-11-22-w9-step-assemblies.md) |
| **L3 — constructos B-rep** | La Fase 7 cerró el 2026-11-18 con 23/23 clases resueltas (14 decodificadas · 3 negativas · 6 abiertas). Su cifra de **0/1,442 STEP exactos** es una línea base histórica, no un resultado actual del corpus. | [cierre](docs/evidence/2026-11-18-phase7-close.md), [progreso actual de STEP exacto](docs/exact-step-progress.md) |
| **Exportación STEP** | `catpart-export` escribe una malla PLY binaria y muestra un resumen JSON; el STEP facetado se genera mediante otro flujo. La generación B-rep STEP exacta está en investigación optativa; la corrida N-401 midió **609/1,381 (44.10%)** (2026-12-13) con la misma métrica; dyn-125 había medido 530/1,381 (38.38%) el 2026-12-09. | [progreso de STEP exacto](docs/exact-step-progress.md) |

### STEP exacto — estado actual (corrida Dev 2026-12-09 · reevaluación TR-1700 2026-12-07)

Estamos midiendo si la geometría decodificada de CATIA puede producir sólidos
STEP exactos y válidos en OCCT. Este trabajo es independiente de la exportación
de mallas facetadas que ya se entrega. Hay que mantener separados estos tres
marcadores y nunca combinarlos:

| Medida | Último resultado medido | Qué significa |
|---|---|---|
| Corpus Dev completo (1,381 piezas) | **609 exactas de 1,381 (44.10%)**, medidas el 2026-12-13 (N-401) con el contrato Rule 1 actual: 79 piezas ganadas y ninguna perdida frente a dyn-125, que midió 530/1,381 (38.38%) el 2026-12-09. Wave 5 histórica fue 502 (36.35%) con el contrato anterior. | Cifra actual de STEP exacto con la tolerancia de volumen aplicada por Rule 3 persistida por fila. Esa tolerancia es por pieza (máx. 8.617412), así que 389 filas exactas superan 1e-4 de error relativo de volumen y 45 filas exactas llevan una tolerancia aplicada mayor que 0.1: pasar no implica una concordancia de volumen ajustada ([nota N-401](docs/evidence/2026-12-13-n401-dev-rerun.md), [CSV de piezas](docs/evidence/data/n401-dev-parts.csv); antes [nota dyn-125](docs/evidence/2026-12-09-dyn-125-current-rule1-dev.md), [CSV de piezas](docs/evidence/data/dyn-125-dev-parts.csv)). La comparación con wave 5 es observacional, no causal. La fidelidad de caras CATIA es una vía aparte. |
| Prueba optativa de record sets | Prueba histórica y acotada: la corrida dyn-81 registró **92/92 candidatos + 2 controles** pasando las reglas 1–3; 984 caras emitidas en 94 filas ([nota](docs/evidence/2026-12-08-dyn-81-record-set-exact.md), [CSV resumen](docs/evidence/data/dyn81-record-set-exact-summary.csv)). | No es una cifra de corpus: son 94 filas de record sets, no 94 piezas del corpus ni prueba de que cada record set sea un cuerpo CATIA. Es anterior a la corrección de Rule 1; sus superficies y nombres siguen siendo elegibles y no se ha repetido la corrida. |
| TR-1700 / Issue #83 | **Último veredicto comprometido (reevaluación wave-6, dyn-51, 2026-12-07): 0/9 archivos STEP** superaron el 50% de caras del oráculo emparejadas (métricas estricta y half-cylinder). Half-cylinder emparejó **14.098/442.668 caras (3.18%)**. La meta es al menos 5/9 ([nota wave-6](docs/evidence/2026-12-07-issue83-wave6-reeval.md), [CSV resumen](docs/evidence/data/issue83-wave6-summary.csv)). | El veredicto es anterior a la corrección de Rule 1; repetirlo con el contrato actual sigue pendiente. Objetivo distinto de fidelidad frente a CATIA; validar un sólido no implica emparejar sus caras con el oráculo. |

Cambios recientes ya integrados en `main`: recuperación del decoder compact see-body
(#185), prueba optativa de exact STEP por record set (#187), restauración del
contrato preregistrado de Rule 1 (#189) y conservación del signo del volumen de
malla (#188). La corrida N-401 de Dev completo (2026-12-13) es el resultado actual de
Rule 1 (609/1,381); reemplaza el resultado de dyn-125 (530/1,381) y las
estimaciones posteriores, y sus verificaciones de preflight y artefactos pasaron. La
fidelidad de caras en TR-1700 se reevaluó en wave-6 (dyn-51, 0/9 archivos STEP
sobre el 50%), así que repetirla con el contrato actual sigue pendiente.
Definiciones, evidencia y próximos pasos están en la [página de progreso de
STEP exacto](docs/exact-step-progress.md).

> **Las cuádricas de L3 se reconocen a partir de la teselación, no se leen
> como registros B-rep exactos.** Los cilindros, conos y esferas contados
> como "decodificados" se ajustan a los triángulos guardados por CATIA; esa
> cobertura de constructos no demuestra sólidos exactos. El cierre de Fase 7
> midió 0/1,442 sólidos STEP exactos el 2026-11-18; la corrida dyn-125
> posterior midió 530/1,381 (38.38%) y la corrida N-401 609/1,381 (44.10%)
> ([progreso](docs/exact-step-progress.md)).

### Qué significa pasar L2 — desglose de calidad (Dev, 1,381 piezas)

En el árbol actual todo fallo L2 es una pieza **sin ninguna malla**: el
propio exporter rechaza cualquier registro que rompería el chequeo de
manifold y filtra los miembros degenerados, así que esos dos chequeos
nunca fallan. Pasar L2 significa por tanto "la pieza produjo una malla no
vacía"; no mide completitud ni distancia a la geometría real. Clases
exclusivas (cada pieza contada una vez). El estado L2 y las categorías de
calidad vienen de la corrida aceptada `20261212T020324Z-9a461f`. Pérdida e
inferencia vienen del bloque `quality` del resumen
de exportación sobre el mismo `src/`, la misma definición que usa el aviso del
visor:

| Clase | Piezas | Proporción |
|---|---:|---:|
| Pasa, `quality` complete: nada declinado ni inferido | 515 | 37.3% |
| Pasa, solo geometría declinada | 25 | 1.8% |
| Pasa, solo soldaduras inferidas `dup-pin` | 680 | 49.2% |
| Pasa, geometría declinada **y** soldaduras `dup-pin` | 60 | 4.3% |
| Falla — sin malla (`empty-mesh` 72, `missing-geometry-store` 19, `empty-geometry-store` 10) | 101 | 7.3% |
| **Total** | **1,381** | 100% |

Vistas solapadas de las mismas filas: 85 piezas que pasan declinaron
geometría (25 + 60) y 740 dependen de la inferencia `dup-pin` (680 + 60).

**Dos conteos, dos definiciones.** Las 85 son piezas cuyo bloque `quality`
nombra alguna unidad declinada, incluidos loops de entrada de curva sin
coordenadas y registros de ruta rechazados, que no tienen área medible.
La cuenta de área `F_int` de abajo viene de la auditoría del 2026-11-29;
el informe de fitness actual no la recalcula. El "121" anterior de la auditoría
usaba otro conjunto de clases de warning: contaba `unused-pool-vertices` y
los `members-filtered` degenerados, que no pierden superficie, y omitía los
registros de ruta rechazados. La cifra vigente de piezas declinadas es 85.
`dup-pin` suelda un skip-slot de entrada
de curva al vértice escrito anterior; su propia evidencia lo cifra en
95.6% sobre los loops verificables, y el 90.4% de los loops soldados no se
puede verificar ([análisis de curve-entry](docs/evidence/2026-11-12-curve-entry-analysis.md)).

Solo dos referencias externas son la misma teselación que su pieza (Audi
R8, Ducati Motor). Con el decodificador actual ambas están completas a
menos de 1 mm: **área neta faltante 0.02% (Audi) y 0.00% (Ducati)**. Esas
cifras valen **solo para esas dos piezas**, no para el resto del corpus,
donde 84 piezas Dev que pasan declinaron geometría y las 82 piezas
see-body de W26/W28 (un solo repositorio) no tienen ningún oráculo. En los dos
oráculos, la distancia de superficie nuestra→ref es p95 0.00026 / máx
0.00099 mm (Audi) y p95 0.000035 / máx 0.00081 mm (Ducati). El máximo
ref→nuestra es de 18.5 mm en Audi, en los 15 triángulos de la referencia que
faltan en la exportación. Sin `dup-pin` faltaría el **21.54% y el 6.56%**.
Todos los triángulos que añade la soldadura son triángulos exactos de la
referencia (57,498/57,498 y 22,367/22,367; el "73–77%" anterior era la clave
de redondeo a 1 µm de W12, ver la
[Fase 4](docs/evidence/2026-11-29-phase4-fidelity-and-laws.md)). En todo el
corpus, la soldadura mueve L2 en una pieza (1,247 → 1,246, medido antes de W28), pero aporta el
28.2% de los triángulos de las piezas dev que la usan y 625 de sus
cascarones cerrados ([ablación de la Fase 3](docs/evidence/2026-11-29-phase3-dup-pin-ablation.md); las cifras de 12–17%
faltante publicadas antes se midieron sobre el árbol del 2026-11-22, antes
de la ley 4-bit y de W26).

La geometría declinada se mide en mm² como `F_int`, una cota superior del
área faltante: 53 de 1,352 piezas Dev exportadas declinan algo. Se publica
como distribución, porque su cola contiene registros mal leídos que el guard
hizo bien en rechazar. Qué reglas de decodificación cuentan como `law` (≥ 5
piezas adoptantes de ≥ 2 repositorios) y cuáles como `candidate` queda
registrado por regla, con los adoptantes medidos. Dodge Challenger es un
`invalid-oracle` y no se puntúa. Un held-out v2 tomado solo de repositorios
nunca vistos se propone aparte
([Fase 4](docs/evidence/2026-11-29-phase4-fidelity-and-laws.md),
[held-out v2](docs/design/heldout-v2.md)).

### L2 por versión de CATIA y calidad (Dev)

| Versión | Piezas | Pasan | % | Limpias | Solo declinada | Solo `dup-pin` | Declinada + `dup-pin` | Sin malla |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| R19–R21 | 948 | 932 | 98.3% | 238 | 3 | 631 | 60 | 16 |
| R15–R18 | 158 | 127 | 80.4% | 101 | 0 | 26 | 0 | 31 |
| Sin marcador CNEXTINFOS (154 traen tokens pre-R15 V5R8–R14) | 240 | 188 | 78.3% | 151 | 22 | 15 | 0 | 52 |
| R23–R24 | 30 | 28 | 93.3% | 22 | 0 | 6 | 0 | 2 |
| R25+ (R25, R26, R28, R32) | 5 | 5 | 100% | 3 | 0 | 2 | 0 | 0 |
| **Todas** | **1,381** | **1,280** | **92.69%** | **515** | **25** | **680** | **60** | **101** |

**Punto ciego de versiones:** las versiones modernas casi no están
representadas — R25–R32 suman **5 piezas (6 archivos) en Dev y ninguna en
held-out**, y **no hay cobertura de R33–R35** (V5-6R2023 en adelante).
Dentro de R15–R18, R18 sola pasa 14/29 (48.3%).

### Dos baselines, nunca mezclados

| Baseline | Población | L1 | L2 | Corrida |
|---|---|---:|---:|---|
| **A, legado** | Dev 1,381 piezas; held-out 61 piezas, un solo repositorio (Motor-V6, R20/R21) | Dev 1,745/1,751; held-out 73/73 | Dev **1,249/1,381 (90.44%)**; held-out **57/61 (93.44%)** | `20261129T192008Z-6b280b` |
| **B, held-out v2** | 319 piezas nunca vistas, 26 dueños, congelado el 2026-11-29; 72 de ellas R25–R32 | 319/319 (por construcción: el censo excluyó los 3 de 783 candidatos que fallaron L1, una tasa L1 de censo de 780/783 = 99.62%) | **292/319 (91.54%)** | `20261129T180334Z-7897bb` (una vez, solo lectura) |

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
`missing-geometry-store` y **2 `not-manifold`**. Esa última clase no aparece
en ninguna fila del baseline A. De las 292 piezas que pasan, `quality` es
`complete` en 103, `inferred` en 166, `partial+inferred` en 20 y `partial`
en 3. El baseline B se midió una vez y no se cambió ningún código ni regla a
partir de sus resultados. R33–R35 siguen sin probar: no se encontró ninguna
fuente ([held-out v2](docs/design/heldout-v2.md)). Los archivos del held-out
v2, como el corpus, se usan solo localmente: el repositorio y el sitio
público llevan sus metadatos (sha256, URL de origen, licencia) y ninguno de
sus bytes.

Notas:

- La población L2 es solo de piezas: los products muestreados no llevan
  stores de geometría (0/37 — negativo documentado,
  [docs/evidence/2026-11-08-geometry-payloads.md](docs/evidence/2026-11-08-geometry-payloads.md)).
- De las 101 piezas Dev que fallan, 48 son negativos documentados: 44 solo
  contienen planos de referencia no acotados (no hay superficie que mallar)
  y 4 son stubs que no son CATPart. El techo honesto de Dev con la definición
  actual es por tanto 1,333/1,381 = 96.52% — un techo medido, no un resultado,
  y el denominador no se redefine
  ([censo dyn-129](docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md),
  [negativo de planos de referencia](docs/evidence/2026-11-29-reference-plane-only.md)).
- Las transformaciones no decodificables se clasifican como tales y las
  piezas no resueltas se preservan en el árbol de instancias; contra el
  oráculo STEP del submarino ninguna instancia rotada se muestra como
  `identity` (corregido 2026-11-29: identidades refutadas 3 → 0). Costo:
  20 instancias de `MD-MTU-16V-652-MB81` pasaron de `identity` a
  `undecodable`, 17 de ellas hermanas cuya colocación STEP es identidad
  pero no se puede derivar de los bytes
  ([corrección W9](docs/evidence/2026-11-22-w9-step-assemblies.md)).
- El visor de piezas muestra un aviso visible cuando una exportación es
  parcial (registros declinados) o inferida (soldaduras `dup-pin`,
  conectividad de grilla inferida, superficies B-spline sin recortar),
  a partir del bloque `quality` del resumen.

## Cuándo NO usar esto

Cada afirmación de abajo es un negativo documentado registrado en un
artefacto comprometido, citado como ruta:línea. La declaración de
alcance terminal está en
[ADR-0004](docs/adr/0004-terminal-state-web-viewer.md).

- **Geometría exacta / manufactura (B-rep, sólidos STEP AP203/AP214):** la
  salida predeterminada son triángulos. El cierre de Fase 7 midió 0/1,442
  sólidos STEP exactos; la corrida posterior dyn-125 midió 530/1,381 (38.38%)
  y la N-401 609/1,381 (44.10%) con el contrato Rule 1 actual
  ([progreso](docs/exact-step-progress.md)). En el cierre de Fase 7, 0/76
  shells cerradas satisfacían la ley de emparejamiento B-rep de segmentos de
  loop y el exportador se negaba a
  inventar topología ([docs/ROADMAP.md:288-294](docs/ROADMAP.md),
  [estado actual](docs/exact-step-progress.md)). La superficie
  STEP que se entrega es facetada (53/1,442) y no lleva estructura de
  producto ([docs/releases/v1.0.md:239-247](docs/releases/v1.0.md)).
- **Metrología y tolerancias:** un paso de L2 certifica legalidad
  topológica — una malla manifold no vacía — nunca completitud de
  superficie ni distancia a la geometría real
  ([docs/releases/v1.0.md:182-186](docs/releases/v1.0.md)). 84 piezas Dev
  que pasan declinaron geometría y 732 dependen de la inferencia
  `dup-pin` ([README.es.md:100-101](README.es.md#L100-L101)); solo dos piezas tienen una
  referencia externa válida y esas cifras valen únicamente para ellas
  ([README.es.md:115-127](README.es.md#L115-L127)). Revisa siempre el bloque `quality` y los
  avisos del resumen de exportación.
- **Archivos cuyo payload no lleva contenido mallable:** el cierre de la
  Fase 4 cerró a nivel de bytes las familias de fallo — 128 stores sin
  pool llevan cero registros de facetas (estructuralmente incapaces de
  una exportación), 125 cabeceras sin localizador son inalcanzables por
  construcción, las coordenadas de elemento de la familia UV no están
  en el payload — y la barra se re-ajustó al techo medido, margen 0
  ([docs/ROADMAP.md:133-141](docs/ROADMAP.md); el techo es medido, no un
  trabajo pendiente,
  [docs/releases/v1.0.md:129-142](docs/releases/v1.0.md)). Esas
  ausencias están en los bytes; ninguna regla de decode puede exportar
  la geometría que el payload no contiene.
- **Leer el titular L3 como geometría decodificada:** 23/23 es cobertura
  de constructos — 14 decodificados + 3 negativos documentados +
  6 abiertos documentados, candidatos 0 — y publicarlo como "todos
  decodificados" sería falso
  ([docs/evidence/data/br6-l3-claims.csv:3-7](docs/evidence/data/br6-l3-claims.csv),
  [docs/releases/v1.0.md:76-80](docs/releases/v1.0.md)). No existe una
  tasa de corpus agregada para L3: la tasa de contexto 0.6530 se
  "reporta junto al titular, nunca hace gating"
  ([docs/evidence/data/br6-l3-claims.csv:17](docs/evidence/data/br6-l3-claims.csv)),
  y las cuentas congeladas de las ocho celdas de denominador sin
  procedencia no son tasas de decode
  ([docs/agents/br6-vocabulary-provenance.md:52](docs/agents/br6-vocabulary-provenance.md),
  [docs/releases/v1.0.md:219-233](docs/releases/v1.0.md)). Los techos
  publicados de los seis abiertos son cotas, no tasas de decode
  ([docs/releases/v1.0.md:158-178](docs/releases/v1.0.md)); el "techo"
  SRF-05 de 4,289 loops fue retirado y no debe citarse
  ([docs/ROADMAP.md:287](docs/ROADMAP.md)).
- **Archivos CATIA V5 R18, pre-R15 o R25+:** R18 pasa el 48.3%; los
  archivos sin marcador de versión (154 de 240 traen solo tokens
  V5R8–R14) pasan el 68.3%; R25–R32 son 5 piezas en Dev y la banda sin
  marcador es 0/7 en held-out v2; R33–R35 no están probados — no se
  encontró una fuente candidata (tabla L2 por versión, punto ciego y
  bandas baseline-B arriba,
  [README.es.md:158-172](README.es.md#L158-L172);
  [docs/design/heldout-v2.md:65-67](docs/design/heldout-v2.md)).
- **Extraer geometría del `.CATProduct` en sí:** los products no llevan
  store de geometría — censo 0/382, 0/374 jerarquía de name-table — y el
  visor de ensamblajes resuelve estructura, colocación de instancias y
  transformaciones, no geometría de producto
  ([docs/ROADMAP.md:236](docs/ROADMAP.md),
  [docs/releases/v1.0.md:124-127](docs/releases/v1.0.md)).
- **Ensamblajes cuyas colocaciones de instancia el binario no puede
  atribuir:** esas instancias se clasifican `undecodable` y se muestran
  sin colocación — sin enmascaramiento identity-fallback
  ([docs/ROADMAP.md:238](docs/ROADMAP.md);
  [docs/evidence/2026-11-22-w9-step-assemblies.md:70](docs/evidence/2026-11-22-w9-step-assemblies.md)).
- **Como conversor de referencia:** para la mayoría de las piezas no hay
  verdad de terreno; el visor es un inspector de decode parcial, no un
  visor CAD ([docs/releases/v1.0.md:211-215](docs/releases/v1.0.md)). Las
  cifras de arriba son tasas de sanidad, no de exactitud.

## Estado del proyecto (ADR-0004, enmendado 2026-11-29)

**Activo.** El plan por fases cerró en `v1.0` (2026-11-18) y esas fases
siguen cerradas; el decoder y el visor del navegador siguen en
mantenimiento activo. Las cifras reportadas llevan su fecha de corrida y
su árbol. La recuperación del árbol de operaciones, los parámetros
editables y el B-rep exacto quedan fuera de alcance
([ADR-0004](docs/adr/0004-terminal-state-web-viewer.md)).

## Inicio rápido

Requiere Python ≥ 3.11. Sin instalación de CATIA, sin licencia.

```console
$ pip install .

$ catpart-inspect model.CATPart      # JSON schema-v1: cabecera, inventario
                                     # de contenedores, document_name, trailer
$ catpart-export model.CATPart -o mesh.ply
                                     # exportación de geometría (PLY binario);
                                     # los fallos clasificados salen con código 1
                                     # y un JSON error_class en stderr
$ catpart-fitness                    # protocolo de fitness del corpus
                                     # (ADR-0001); ejecutar desde la raíz
```

Opción en el navegador (sin instalar nada): el
[visor](https://madmanjohnsmith.github.io/catpart-parser/viewer/viewer.html)
de arriba — órbita/zoom, wireframe/sólido, panel de metadatos, overlay de
curvas, compuerta de sanidad en el navegador, vista de ensamblaje
explosionada.

## Documentación

| Documento | Contenido |
|---|---|
| [docs/format/README.md](docs/format/README.md) | La documentación del formato `.CATPart`/`.CATProduct` obtenida por ingeniería inversa |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Plan fase por fase y bloques de estado |
| [docs/adr/](docs/adr/) | ADRs: 0001 protocolo de fitness · 0002 parser Python-first · 0003 corridas locales de fitness + publicación en gh-pages · 0004 visor web y cierre en v1.0 (enmendado 2026-11-29: mantenimiento activo) |
| [docs/specs/](docs/specs/) | Autoridades de diseño por fase (visor, visor de ensamblajes) |
| [docs/evidence/](docs/evidence/) | Notas de evidencia fechadas + CSVs de claims detrás de cada cifra titular |
| [docs/corpus-report.md](docs/corpus-report.md) | El corpus público: composición y resumen de triage |
| [docs/research/format-landscape.md](docs/research/format-landscape.md) | Estudio de los lectores de CATIA existentes (el contexto de *Por qué*, en detalle) |

## Hoja de ruta

| Nivel / Fase | Entregable | Estado |
|---|---|---|
| L0 | Corpus público + triage a nivel de bytes con evidencia reproducible | hecho (Fases 0/1) |
| L1 | Mapa de contenedores/secciones, metadatos, inventario de contenedores, nombres | hecho (Fase 3) |
| L2 | Geometría básica: mallas renderizables; **STEP facetado (malla triangular, no B-rep exacto)** | cerrada el 2026-11-13 con la barra re-ajustada de 74.80% (barra original 80%); tasa actual 92.69% (corrida 20261212T020324Z-9a461f; 1,280/1,381 Dev, 61/61 held-out) |
| Fase 5 (Visor: Piezas) | Parseo de .CATPart en WebAssembly en cliente, render 3D WebGL | hecho (Fase 5) |
| Fase 6 (Ensamblajes) | Parseo de .CATProduct en cliente, instanciación multi-pieza, colocación 3D | hecho (Fase 6) |
| L3 | Constructos B-rep: grafo topológico + **STEP facetado (no B-rep exacto, sin sólidos CAD precisos)** | La cobertura de constructos cerró el 2026-11-18 — 14 decodificados · 3 negativos · 6 abiertos. Su base fechada de 0/1,442 STEP exactos es histórica; dyn-125 midió después 530/1,381 y N-401 609/1,381, con la tolerancia aplicada de Rule 3 persistida por fila ([README.md:338](README.md#L338)). |

## Progreso

Resumen spec por spec — el estado autoritativo por ticket vive en el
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

## Arquitectura

Dos implementaciones mantenidas en sincronía por el arnés de fidelidad (última corrida de corpus completo sobre el árbol del 2026-11-29; ver *Qué funciona hoy*) ([README.md:357](README.md#L357)): la
referencia en Python (`src/catpart/`) y el port Rust→WASM (`port/`) que
alimenta al visor del navegador. El pipeline de ensamblajes:

```mermaid
flowchart TD
    subgraph Ingestion["1. Ingesta Multi-Archivo (Navegador)"]
        ZIP[".zip comprimido"] --> CAT["Catálogo Virtual de Archivos"]
        DIR["Arrastrar carpeta"] --> CAT
        FILES[".CATProduct + .CATParts"] --> CAT
    end

    subgraph RustWasm["2. Pipeline Rust WASM (port/src/product)"]
        PROD[".CATProduct binario"] --> FRAME["Escáner de Framing y Pools\n(escáner fe 7c 02)"]
        FRAME --> PAIR["Motor de Emparejamiento\n(PartNumber, InstanceName)"]
        PROD --> TRANS["Decodificadores de Transformación\n(registros 129B / 81B / R15)"]
        TRANS --> BIND["Motor de Binding\n(secuencial 1:1 / proxy)"]
        PAIR --> WASM["Límite WASM\n(decode_product_structure)"]
        BIND --> WASM
    end

    subgraph ViewerScene["3. Grafo de Escena 3D en Navegador (Three.js)"]
        CAT --> STEM["Emparejador de Stems Normalizado\n(por nombre, case-insensitive)"]
        WASM --> STEM
        STEM --> CACHE["Caché de Geometría\n(Asignación Única por Pieza)"]
        CACHE --> INST["Nodos de Instanciación 3D\n(Buffers GPU Compartidos)"]
        INST --> EXP["Transformación de Vista Explosionada"]
        EXP --> CANVAS["Escena WebGL Canvas"]
    end

    subgraph Classification["4. Árbol UI e Invariante Anti-Enmascaramiento"]
        STEM --> CLAS{"Estado de Instancia"}
        CLAS -->|Pieza Cargada + Transformación Decodificada| PLACED["Colocada / Placed (Matriz Espacial T)"]
        CLAS -->|Pieza Cargada + Sin _Position| IDENT["Identidad (Origen por Defecto)"]
        CLAS -->|Pieza No Cargada| UNRES["Pieza No Resuelta (Preservada en Árbol)"]
        CLAS -->|Transformación No Decodificable| UNDEC["No Decodificable (Clasificada, NUNCA en Origen)"]
        PLACED --> TREE["Árbol de Ensamblaje y Conteos de 4 Estados"]
        IDENT --> TREE
        UNRES --> TREE
        UNDEC --> TREE
    end
```

## Desarrollo

Layout del repositorio:

| Ruta | Contenido |
|---|---|
| `src/catpart/` | Implementación de referencia en Python (`catpart-inspect` / `-export` / `-fitness`) |
| `port/` | Port Rust → WASM que alimenta al visor del navegador (toolchain fijado en `port/rust-toolchain.toml`) |
| `docs/` | docs de formato, ROADMAP, ADRs, specs, evidencia |
| `fitness/` | `history.jsonl` + reportes por corrida (append-only) |
| `manifests/` | CSV del manifest del corpus |
| `scripts/` | scripts de triage, publicación de fitness, runners de aceptación |
| `viewer/` | fuentes del visor del navegador — publicadas desde la rama `gh-pages` |

Setup local y merge gate (espejo de CI):

```console
$ python -m venv .venv && .venv/bin/pip install -e '.[test,lint]'
$ scripts/check.sh    # ruff fijado + pytest + la suite cargo de port/
```

El corpus nunca se commitea, descarga ni cachea — CI corre sin fixtures
(ADR-0003); las corridas reales de fitness suceden localmente en la máquina
que tiene `corpus/` y publican a `gh-pages`.

## Método

- **Dirigido por corpus.** El fitness es la proporción del corpus que parsea
  limpiamente (L1), más la proporción de sanidad geométrica L2 de las piezas
  cuya exportación es sana (malla manifold no vacía, bounding box finito;
  el volumen cerrado donde se espera se reporta como componente, no como
  compuerta). L2 es un sanity gate, no una medida de fidelidad: en el
  árbol actual su único chequeo que falla es "sin malla".
- **Dirigido por evidencia.** Cada afirmación estructural está atada a rangos
  de bytes concretos y digests de archivo; los hallazgos negativos también se
  registran.
- **Ingeniería inversa solo para interoperabilidad.** Documentamos estructuras
  observadas; no se redistribuye código propietario. Ver *Legal* abajo.

## Legal

Ingeniería inversa de un formato de archivo para interoperabilidad. Este
proyecto no redistribuye código de Dassault ni usa especificaciones filtradas.
La documentación del formato producida aquí se deriva de observar archivos
reales y el comportamiento documentado de herramientas.

## Licencia

[Apache-2.0](LICENSE) — elegida por su concesión explícita de patentes.
