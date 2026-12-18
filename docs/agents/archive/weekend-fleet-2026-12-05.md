# Flota de fin de semana 2026-12-05/06 — exact STEP solids (4 máquinas × 3M tokens GLM-5.3-Flash)

**Fecha** 2026-12-02 · **Base** `main @ 29cd877` · **Decisión del owner (2026-12-02)**: el objetivo
principal del fin de semana es **subir el número de sólidos STEP exactos**, hoy **0/1,442**
(`docs/evidence/2026-11-19-fidelity-close.md` §2), medidos contra un lector independiente y contra los
STEP que exportó CATIA.
**Modelo** ZCode `account:zai-start-plan\GLM-5.3-Flash` (GLM-5.4 falla en agentvm1/2).
**Presupuesto** 3M tokens por máquina, gastados en artefactos comprometidos que muevan la cifra.

Estado de ramas al 2026-12-02: no queda nada sin mergear. Todas las ramas `fleet/*`, `integrate/*` y
`docs/roadmap-cad-agent-track` están contenidas en `main`; `fleet/integration-dryrun` y
`fleet/integration-fix-r13` son versiones anteriores del mismo trabajo (`main` lleva sus fixes).

## 0. Por qué 0/1,442 y por qué se puede mover

El exportador exacto actual (`src/catpart/brep/step_export.py`, modo `exact`) parte del grafo BR6, que
solo se materializa en stores pool-only (281/1,317) y solo acepta anillos `0x4c` planos: **0/76 por
construcción** (`docs/agents/br6-graph-design.md` §4.3). Ese techo es del camino elegido, no de los datos.

Medido el 2026-12-02 (esta sesión):

| Hecho | Cifra | Fuente |
| :--- | ---: | :--- |
| Partes con malla L2 **cerrada, manifold y orientada** | **974 / 1,436** | `fitness/reports/20261129T192008Z-6b280b.json`, `l2.mesh` |
| Sólidos en los 9 STEP exportados por CATIA (TR-1700) | 20,669 `MANIFOLD_SOLID_BREP` | `~/.local/state/catpart-parser/w9-sub/…snapshot.20/*.stp` (gallifrey) |
| Caras en esos STEP | 443,565 `ADVANCED_FACE` | ídem |
| … de ellas `PLANE` / `CYLINDRICAL_SURFACE` | 337,525 (76.1%) / 95,521 (21.5%) | ídem |
| … `TOROIDAL` / `CONICAL` / `SPHERICAL` | 4,044 / 3,565 / 363 (1.8%) | ídem |
| … `B_SPLINE_SURFACE_WITH_KNOTS` / revolución / extrusión | 1,916 / 134 / 44 (0.5%) | ídem |
| Kernel independiente disponible | OpenCASCADE vía `cadquery-ocp` (Python 3.12, `uv`) instala y carga | `STEPControl_Reader`, `BRepCheck_Analyzer` importan |

Lectura: CATIA guarda una teselación **por cara** (sus vértices yacen sobre la superficie exacta a
precisión f32). En 974 partes esa teselación ya forma un sólido cerrado. Si la agrupación por cara se
recupera de los bytes, una cara plana se reconstruye exacta (plano + aristas rectas), y un cilindro se
ajusta con residuo f32 y se confirma con los círculos `33 37` decodificados (centro+radio). Con planos y
cilindros se cubre el 97.6% de las caras que CATIA exporta en el oráculo.

## 1. La métrica (pre-registrada; nada se cuenta por auto-reporte)

Una parte cuenta como **exact STEP solid** si y solo si, sobre el archivo que emite nuestro exportador:

1. **Exacto por construcción**: solo `ADVANCED_FACE` con superficie analítica (`PLANE`,
   `CYLINDRICAL_SURFACE`, `CONICAL_SURFACE`, `SPHERICAL_SURFACE`, `TOROIDAL_SURFACE`) o
   `B_SPLINE_SURFACE_WITH_KNOTS` decodificada; **ninguna cara-triángulo**. Cada cara lleva en su nombre la
   procedencia: `decoded` (parámetros leídos de bytes) o `fitted rms=<x> max=<y>` (ajuste a la teselación).
2. **Válido para un kernel independiente**: OpenCASCADE lo lee (`STEPControl_Reader`), da exactamente un
   sólido por shell, `BRepCheck_Analyzer.IsValid() == True`, shell cerrado.
3. **Fiel a los bytes**: todo vértice de la teselación decodificada queda a ≤ 1e-3 mm de la superficie del
   sólido (OCCT `BRepExtrema_DistShapeShape` o muestreo equivalente) y el volumen del sólido difiere del de
   la malla en ≤ el error de cuerda declarado (planos: ≤ 1e-6 relativo).

La cifra se reporta como `exact_step: {solids, parts, by_surface}` en el reporte de fitness, **reportada y
no gate** (el no-regret sigue en L1/L2/L3) hasta que el owner la promueva.

**Fidelidad contra CATIA nativo** (segunda cifra): sobre la población TR-1700, por instancia emparejada
con la ley R de W9, comparar nuestro sólido con el de CATIA: nº de caras, tipo de superficie por cara,
parámetros (normal/offset, eje/radio) y volumen. Se publica `% de caras emparejadas` y `% de sólidos con
todas las caras emparejadas`.

**Predicción publicada antes de correr** (la llena wk-gal-1, viernes): cota superior = nº de partes de las
974 cuyas caras son todas planas y/o cilíndricas según el ajuste. Se publica antes de que exista el emisor.

## 2. Preparación (viernes, antes de despachar)

1. Encender TARDIS, agentvm1 y agentvm2; `t3_environment_links` debe mostrarlos alcanzables (el
   2026-12-02 los tres estaban `unreachable`).
2. En cada máquina: `git switch main && git pull --ff-only`, venv con `pip install -e '.[test,lint]'`,
   toolchain Rust con `wasm32`, y `bash scripts/check.sh` verde **antes** de despachar.
   En gallifrey, el 2026-12-02 el `.venv` apuntaba a una ruta inexistente (`/home/alan/catpart-parser/…`;
   se recreó) y Rust falló bajo `sccache` (rustc exit 254): correr el gate con `RUSTC_WRAPPER=`.
3. Kernel de validación en cada host: `uv venv -p 3.12 ~/.local/share/catpart-occ && VIRTUAL_ENV=… uv pip
   install cadquery-ocp`. El validador lo invoca como proceso aparte (no es dependencia del paquete).
4. Datos (desde gallifrey):
   - corpus a agentvm1 y TARDIS: `rsync -a /home/alan/dev/catpart-corpus/ <host>:/home/alan/catpart-corpus/`
     (3.8 GB; agentvm2 ya lo tiene);
   - oráculo a TARDIS: `rsync -a ~/.local/state/catpart-parser/w9-sub/ tardis:~/.local/state/catpart-parser/w9-sub/`
     (3.5 GB: 9 `.stp` + 757 `.CATPart`).
5. Máx. 2 sesiones simultáneas por host (`dispatch-recipes.md`): carril A implementa, carril B verifica a
   otro host.

## 3. Interfaces y propiedad de archivos

wk-gal-0 (abajo) fija primero, en `main`, el contrato compartido para que los cuatro hosts trabajen en
paralelo sin pisarse:

```python
# src/catpart/brep/exact_types.py
@dataclass(frozen=True)
class FaceGroup:        # una cara de CATIA según los bytes
    face_id: int
    triangles: tuple[tuple[int, int, int], ...]   # índices al pool de la malla exportada
    provenance: str     # "record" (ley de bytes) | "segmented" (geométrica, etiquetada)
@dataclass(frozen=True)
class FaceSurface:      # su superficie
    entity: str         # PLANE | CYLINDRICAL_SURFACE | CONICAL_SURFACE | SPHERICAL_SURFACE | TOROIDAL_SURFACE | B_SPLINE_SURFACE_WITH_KNOTS
    params: dict        # origen/normal, eje/radio, …
    provenance: str     # "decoded" | "fitted"
    rms_mm: float; max_mm: float
```

| Host | Dueño de | Entrega a los demás |
| :--- | :--- | :--- |
| **agentvm2** (corpus) | `src/catpart/geometry/composite.py` + port, canal `face_id` de la malla | `FaceGroup` por parte desde bytes |
| **gallifrey** (corpus, oráculo, coordinador) | `exact_types.py`, `src/catpart/brep/surface_fit.py` (nuevo; reutiliza `quadrics.py`), `scripts/triage/exact_step_validate.py`, reporte de fitness | `FaceSurface` por cara; el validador OCCT; la cifra |
| **agentvm1** | `src/catpart/brep/exact_solid.py` (nuevo), `step_export.py` | topología (loops, aristas, vértices) + escritura STEP del sólido |
| **TARDIS** (oráculo) | `scripts/triage/step_oracle_*.py` (nuevos) | lector de los STEP de CATIA, emparejamiento por instancia y por cara |

Ramas `fleet/wk-<host>-<n>-<slug>` desde `main`; **ningún hijo empuja a `main`**; integra el orquestador por PR (§7).

## 4. Colas por máquina

Estimación: 250–400k tokens por ticket → 7–10 tickets por host. Si un ticket depende de otro host que no
ha entregado, el agente trabaja con el stub de `exact_types.py` y fixtures sintéticos, nunca espera ocioso.

### gallifrey — contrato, validador, superficies, la cifra

0. **wk-gal-0 contrato** (viernes, antes de todo): `exact_types.py` + `exact_step_validate.py` (OCCT en
   subproceso: lectura, nº de sólidos, `IsValid`, cerrado, volumen, distancia vértice→sólido) + fixture
   sintético: un cubo exacto pasa, un cubo con una cara abierta falla, un STEP de facetas falla la regla 1.
   Entrega a `main` por PR para que los demás partan de ahí.
1. **wk-gal-1 predicción**: por cada una de las 974 partes, segmentación geométrica simple
   (región de triángulos coplanares a 1e-5 rad) → % de área plana; publicar la cota de partes 100% planas
   y planas+cilíndricas **antes** de que exista el emisor. Nota + CSV.
2. **wk-gal-2 `surface_fit.py` planos**: plano desde la normal almacenada del record cuando existe
   (`decoded`), si no por mínimos cuadrados (`fitted`), con rms/max; rechazar si max > 1e-4 mm.
3. **wk-gal-3 cilindros**: ajuste (reusar `quadrics.py`), confirmar radio contra círculos `33 37` del store
   cuando existan (`decoded` si coincide a 1e-4 mm); conos y toros después.
4. **wk-gal-4 corrida corpus**: pipeline completo sobre las 974 con lo que haya integrado; la cifra
   `exact_step` con desglose de rechazos por causa (validez OCCT, superficie, topología, distancia).
5. **wk-gal-5 reporte**: campo `exact_step` en el reporte de fitness, reportado y no gate, con test que pinne
   el no-gating.
6. **wk-gal-6 fila de fitness** sobre `main` ya integrado: `RUSTC_WRAPPER= bash scripts/check.sh`, una fila con
   `exact_step` reportado, nota con las dos cifras (la integración la hace el orquestador por PR, §7).

### agentvm2 — la cara de CATIA desde los bytes (la ley que habilita todo)

1. **wk-vm2-1 hipótesis H1 "un record de facetas = una cara de CATIA"**: por record, ¿sus triángulos son
   coplanares o yacen en una sola cuádrica? Tasa corpus-wide sobre las 974. Nota + CSV (fact/inference por
   familia: composite, extended, `0x49`, T3, face-gp, see-body, 4 bits).
2. **wk-vm2-2 H1 contra CATIA**: en TR-1700, nº de records por CATPart vs nº de `ADVANCED_FACE` del sólido
   CATIA de la misma instancia (CSV de conteos que deja TARDIS en wk-tardis-2; antes, contar con `grep`).
3. **wk-vm2-3 canal `face_id`**: exponer por triángulo el id de record/cara en la ruta de exportación como
   canal lateral, **sin cambiar los bytes del PLY ni el summary** (`scripts/fidelity_run.py --slice both
   --split all` debe seguir 3,266/3,266). Python primero; paridad Rust si el canal cruza el port.
4. **wk-vm2-4 familias donde H1 falla**: si un record cruza caras (p. ej. tiras que doblan una arista),
   ley de partición por la normal almacenada; si no hay ley, etiquetar `segmented` y no `record`.
5. **wk-vm2-5 dup-pin y welds**: los triángulos añadidos por dup-pin/weld heredan el `face_id` del loop
   que los generó; test sintético.
6. **wk-vm2-6 entrega**: `FaceGroup` por parte para las 974 en JSONL (`~/.local/state`, no comprometido) +
   resumen comprometido: partes con 100% de triángulos en grupo `record`.
7. **wk-vm2-7 drenaje**: verificar el último ticket de agentvm1 (re-correr su reproducción).

### agentvm1 — el sólido (topología + escritura)

1. **wk-vm1-1 caras planas → loops**: dado un `FaceGroup` plano, borde topológico del conjunto de
   triángulos (aristas usadas una vez), loops cerrados, exterior vs interior por área con signo en el plano
   (hecho geométrico, no rol inventado). Tests sintéticos: placa, placa con agujero cuadrado.
2. **wk-vm1-2 aristas**: fusionar segmentos colineales en una `LINE` entre vértices de esquina; arista
   compartida exactamente por dos caras (manifold); vértices = esquinas donde cambia la cara o la dirección.
3. **wk-vm1-3 emisor**: nuevo modo de cara en `step_export.py` (`solid`) o módulo `exact_solid.py` que
   escriba `MANIFOLD_SOLID_BREP` + `CLOSED_SHELL` + `ADVANCED_FACE(PLANE)` + `FACE_BOUND`/`FACE_OUTER_BOUND`;
   el modo `exact` actual queda intacto. Fixture: cubo, prisma en L, placa perforada → pasan wk-gal-0.
4. **wk-vm1-4 cilindros**: aristas plano∩cilindro como `CIRCLE` (o `ELLIPSE` si el plano es oblicuo) desde
   la intersección analítica; costura del cilindro (`seam`) con dos medias caras o una cara con arista de
   costura. Fixture: cilindro, placa con agujero redondo.
5. **wk-vm1-5 corrida sobre partes 100% planas** (lista de wk-gal-1): cifra parcial + causas de rechazo.
6. **wk-vm1-6 unidades**: `length_unit` sigue fail-closed (U2 0/108); el emisor recibe `MM` explícito y lo
   anota como caller-supplied (§4.5 del diseño). No inventar unidad.
7. **wk-vm1-7 conos/toros/esferas** en el emisor (aristas por intersección o por los círculos del store).
8. **wk-vm1-8 drenaje**: verificar el último ticket de agentvm2.

### TARDIS — fidelidad contra CATIA nativo

1. **wk-tardis-1 lector del oráculo**: por cada `MANIFOLD_SOLID_BREP` de los 9 STEP: nº de caras por tipo de
   superficie, parámetros, volumen (OCCT), unidad (MILLI vs metro, nota W9). JSONL + resumen comprometido.
2. **wk-tardis-2 join instancia ↔ CATPart**: con la ley R de W9 (`p32_w9_step_oracle_join.py`), asociar
   cada sólido CATIA a su CATPart y transformación. CSV de conteos de caras por CATPart (lo usa wk-vm2-2).
3. **wk-tardis-3 cota del oráculo**: % de sólidos CATIA solo-planos y planos+cilíndricos (lo que la escalera
   puede alcanzar en esta población).
4. **wk-tardis-4 emparejador de caras**: cara nuestra ↔ cara CATIA por tipo y parámetros (normal ≤ 1e-6 rad
   y offset ≤ 1e-3 mm; eje/radio ≤ 1e-3 mm) tras aplicar la transformación. Test sintético positivo y
   negativo.
5. **wk-tardis-5 tabla de fidelidad**: con lo que exista de los otros hosts, `% caras emparejadas` y
   `% sólidos completos` por STEP; volumen relativo por sólido.
6. **wk-tardis-6 caras sin pareja**: clasificar (tipo, ¿existe el byte en el CATPart?) → lista de trabajo
   para la siguiente ronda.
7. **wk-tardis-7 acceptance de #83 (mitad exacta)**: > 50% de caras emparejadas en ≥ 5/9 STEP, o el techo con
   la causa.
8. **wk-tardis-8 drenaje**: verificar el último ticket de gallifrey.

## 5. Reglas para que el gasto sea trabajo

- **Un ticket = un entregable comprometido** en su rama, con comando de reproducción. Sin commit empujado no
  se cierra la sesión.
- **STOP**: 2 intentos fallidos de la misma hipótesis → nota de negativo con evidencia y siguiente ticket.
- **Nada se cuenta como exacto sin pasar el validador OCCT** de wk-gal-0; una cara ajustada se etiqueta
  `fitted` con su residuo, nunca `decoded`.
- **Un sólido facetado no es exacto**: el modo `facet` existente no suma a la cifra.
- `bash scripts/check.sh` verde antes de cada push; held-out v2 no se abre; cifras en prosa solo desde CSV
  comprometido (`dispatch-recipes.md`).
- Una corrida corpus completa por ticket como máximo.

## 6. Brief de despacho (plantilla para `delegate_task`)

```
Repo catpart-parser en <ruta del host>, rama nueva fleet/wk-<host>-<n>-<slug> desde origin/main.
Objetivo del fin de semana: subir los exact STEP solids (hoy 0/1,442); métrica en
docs/agents/weekend-fleet-2026-12-05.md §1 — un sólido solo cuenta si pasa el validador OCCT.
Ticket: <texto del ticket §4>.
Entregable único: <código+test | nota docs/evidence/2026-12-0X-<slug>.md + CSV en docs/evidence/data/>.
Aceptación medible: <criterio>.
STOP: al cumplir la aceptación, o tras 2 intentos fallidos → nota de negativo con evidencia.
Reglas: dispatch-recipes.md; no abrir held-out v2; RUSTC_WRAPPER= bash scripts/check.sh verde antes de
push; push solo a tu rama, nunca a main; solo tocas los archivos de tu host (§3).
No termines sin un commit empujado. Última línea: rama, SHA, check.sh verde/rojo, cifra medida.
```

## 7. Orquestación e integración (decisión del owner, 2026-12-02)

- **Arranque automático**: tarea programada de T3 el **viernes 2026-12-04 a las 09:01 (America/Mexico_City)**
  en el hilo del orquestador (Claude Opus 5.5, effort medium).
- **El orquestador no implementa**: despacha con `delegate_task` (ZCode `account:zai-start-plan\GLM-5.3-Flash`,
  `target.environmentId` por host; gallifrey = entorno local), lee solo el resumen final de cada hijo, decide el
  siguiente ticket o lo reorienta, y arregla a mano solo lo trivial (conflicto de merge, lint). No hace polling:
  sigue el `next` de cada delegado.
- **Integración continua**: cada ticket cerrado se sube como PR desde su rama a `main`; el orquestador lo
  mergea cuando CI está verde y la verificación cruzada (carril B) no encontró cifras sin respaldo. El contrato
  wk-gal-0 entra primero. No se espera al lunes.
- **Fin**: la corrida termina solo cuando (a) cada host devolvió error de cuota/créditos del start plan en dos
  despachos seguidos (créditos agotados) y (b) todo trabajo útil de las ramas `fleet/wk-*` está mergeado en
  `main` con CI verde, o registrado como negativo en una nota de evidencia en `main`. Entonces una nota
  `docs/evidence/2026-12-0X-weekend-fleet-close.md` en `main` publica las dos cifras (sólidos exactos validados
  por OCCT; caras emparejadas contra CATIA), la lista de PRs y lo que quedó abierto, y se actualiza #83.
- Un host inalcanzable no bloquea: los otros siguen y el orquestador reintenta ese host cada vez que despierta.

## 8. Memoria y escalonado (decisión del owner, 2026-12-02)

Riesgo: el OOM-killer de Linux mata las tareas cuando se agota la memoria. Además, lanzar muchos hijos a la vez
dispara rate limiting del proveedor.

**Memoria** (gallifrey: 23 GB, 12 núcleos, medido 2026-12-02; los demás hosts los mide su primer ticket):

- El primer paso de cada hijo es `free -m` y reportar `MemAvailable`. El orquestador lleva ese dato por host.
- Por host, **como máximo un proceso pesado a la vez**: corrida corpus-wide, fila de fitness, build de cargo,
  OCCT sobre un STEP grande (p. ej. `MD-Medio-Stern.stp`, 314 MB). El segundo carril solo hace trabajo
  liviano (revisión, notas, tests unitarios).
- Todo comando pesado corre con tope:
  `systemd-run --user --scope -p MemoryMax=<50% de MemTotal> -p MemorySwapMax=0 <cmd>`. En gallifrey el tope es 8G,
  porque ahí también corren el orquestador y T3. Sin systemd, usar `ulimit -v`. Así el kernel mata solo ese
  proceso y no la sesión del agente.
- Usar `CARGO_BUILD_JOBS=2`, pytest sin paralelismo extra y corridas de corpus por lotes (`--limit`/`--split`,
  JSONL incremental). Los STEP se leen uno por vez y en streaming, nunca todos en memoria.
- Si un hijo muere por OOM (exit 137, `Killed`, `oom-kill`), no se re-despacha igual: se re-despacha con lote
  más chico o tope menor, y el host baja a un solo carril hasta que un ticket cierre limpio.

**Escalonado:**

- Lanzar un hijo a la vez, con **≥ 3 minutos entre lanzamientos**. El temporizador es un `sleep 180` en
  background, esperado con `t3_background_wait` (es un timer, no polling de un delegado). Orden de arranque:
  wk-gal-0 → TARDIS → agentvm2 → agentvm1 → carriles B.
- Si terminan varios hijos a la vez, sus reemplazos también se lanzan escalonados.
- Un error de rate limit (`429`, `1302`, `rate limit`, `too many requests`) **no** es agotamiento de créditos.
  Se reintenta con backoff de 5 → 10 → 20 → 40 min y se baja en uno la concurrencia global hasta que un
  despacho pase limpio. Solo el error de cuota/saldo del start plan cuenta para la condición de fin (§7).
