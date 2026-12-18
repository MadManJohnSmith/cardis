# Plan ajustado 2026-12-06 — exact STEP solids (1 máquina `gallifrey` · Orquestador Neon + Enjambre multimodelo adaptativo)

**Fecha**: 2026-12-06 · **Base**: `main @ 613ac06` · **Sustituye a**: `docs/agents/weekend-fleet-2026-12-05.md` (plan de 4 máquinas × 3M tokens Start Plan, que nunca arrancó: `scheduled-task:69aa3bf5-a207-4832-a651-4390d1307fa7` quedó `enabled: false`, `lastRunStatus: "never"`).

**Objetivo**: maximizar simultáneamente:
1. **% de sólidos STEP exactos** (hoy **0 / 1,436** partes en `fitness/reports/20261129T192008Z-6b280b.json`, **0 / 1,442** incluyendo 6 misfits `magic_ok=no`), medidos bajo la **métrica pre-registrada (§1)** con validador OpenCASCADE independiente.
2. **Fidelidad contra CATIA V5 nativo** sobre los 9 STEP del oráculo TR-1700 (`~/.local/state/catpart-parser/w9-sub/`): `% de caras emparejadas`, `% de sólidos completos`, exactitud de parámetros/volumen y criterio de aceptación de **#83** (`> 50%` de caras emparejadas en `≥ 5/9` STEP).

**División cognitiva y operativa (decisiones del owner 2026-12-06)**:
- **Orquestador autónomo (hilo detached con contexto fresco)**: `antigravity` → `gemini-pro-orchestrator-neon` (**Orchestrator (Neon)**). Coordina el enjambre completo, ajusta dinámicamente el **throughput / concurrencia por modelo**, crea **nuevas tareas (`dyn-*`)** conforme emergen hallazgos, abre y mergea PRs a `main` automáticamente con CI verde (sin `--admin` ni bypasses), y programa la reanudación de GLM tras cada reset de 5 h.
- **Arquitecto / Descubridor de tareas bajo demanda**: `antigravity` → `gemini-4-neon` con `thought_level: "xhigh"` (**Gemini 4 Neon XHigh / extra**). Subagente visible (`delegate_task`) que el orquestador lanza tras puntos de inflexión de datos (censo H1, forense de Ola 3/4, fidelidad TR-1700 o mesetas) para analizar causas raíz e idear **nuevas tareas de alto impacto (`dyn-*`)** con blueprints cerrados que eleven % de sólidos exactos y fidelidad.
- **Flota especialista de 3 modelos ejecutores en `gallifrey`** (todos verificados en `orchestrator_capabilities`, siempre vía `delegate_task` visible con `isolation: "worktree"`, **nunca `invoke_subagent`** por `AGENTS.md`):
  1. **GLM-5.3-Flash (ZCode Coding Plan, cuotas de 5 h con resets)** — caballo de batalla continuo para contratos/validadores, runners de corpus, baterías de tests sintéticos, integración de fitness y cierre; objetivo: **exprimir el 100% de cada ventana de 5 h** en entregables útiles.
  2. **SubQ Savant 1.4 Free (OpenCode, semana gratis, 4M contexto + caché)** — lectura masiva multi-archivo en un solo contexto cacheado (`composite.py` 4.2k líneas, oráculo STEP, censos H1, matcher TR-1700, forense de JSONL de fallos y auditoría independiente de PRs/CSVs).
  3. **DeepSeek V4.1 Flash 1017 (DeepSeek Harness / OpenCode Go)** — modelo más fuerte en ingeniería de software, matemática geométrica, topología B-Rep y depuración CLI/OCCT (reservado para los núcleos algorítmicos duros y fixes de causas raíz).

---

## 0. Punto exacto donde nos quedamos (verificado 2026-12-06)

- **Git / PRs**: `main @ 613ac06` limpio (`git status` sin cambios), **0 PRs abiertos**, **0 worktrees residuales**, solo `main` y `gh-pages`.
- **Fitness aceptado en `main`** (`fitness/reports/20261129T192008Z-6b280b.json`):
  - **L1**: dev `1,745/1,751` (99.66%), held-out `73/73` (100.0%).
  - **L2**: dev `1,249/1,381` (90.44%), held-out `57/61` (93.44%).
  - **L3**: `23/23` (100%: 14 decoded, 3 documented-negative, 6 documented-open).
  - **Exact STEP solids**: **0 / 1,436** (`step_export.py` modo `exact` solo corre en pool-only y exige anillos `0x4c` de 1 loop → 0/76 por construcción).
- **Población alcanzable medida**:
  - **974 / 1,436 partes** producen malla L2 **cerrada, manifold y orientada** (`925 dev` + `49 held-out`):
    - **948** por ruta `store_facets` (**674 de ellas usan `dup-pin`**).
    - **26** por ruta `seebody_gp` (cada sub-record `0x51`/`0x50` ya es un `CAT3DFaceGP`).
    - Distribución de triángulos: `≤50`: 88 · `51–200`: 137 · `201–1,000`: 235 · `1,001–5,000`: 342 · `5,001–20,000`: 130 · `>20,000`: 42 (**802/974 ≤ 5,000 triángulos**).
  - **332 / 1,436 partes** (`324 dev`) son **manifold abiertas** (`closed=False`), candidatas a rescatar componentes conexos cerrados (sólido + hoja datum).
- **Host local (`gallifrey`)**: 12 núcleos, 23 GiB RAM (~16 GiB disponibles), `.venv`, `uv`, `cargo`/`rustc`, corpus local (`/home/alan/dev/catpart-corpus/`) y oráculo TR-1700 (`~/.local/state/catpart-parser/w9-sub/`). Hosts remotos (`TARDIS`, `agentvm1`, `agentvm2`): `unreachable`, fuera del plan.

---

## 1. La métrica pre-registrada (sin cambios respecto a `2026-12-05` §1)

Una parte cuenta como **exact STEP solid** si y solo si, sobre el `.stp` emitido por nuestro exportador puro Python:
1. **Exacto por construcción**: solo `ADVANCED_FACE` con superficie analítica (`PLANE`, `CYLINDRICAL_SURFACE`, `CONICAL_SURFACE`, `SPHERICAL_SURFACE`, `TOROIDAL_SURFACE`) o `B_SPLINE_SURFACE_WITH_KNOTS` decodificada de bytes; **cero caras-triángulo**. Cada `ADVANCED_FACE` lleva en su nombre la procedencia: `face[<id>] decoded rms=<x> max=<y>` o `face[<id>] fitted rms=<x> max=<y>`.
2. **Válido para kernel independiente (OpenCASCADE)**: `STEPControl_Reader` lee el archivo (`IFSelect_RetDone`), `TransferRoots() > 0`, emite exactamente un `TopAbs_SOLID` por shell exterior cerrado (o `BREP_WITH_VOIDS` si hay cavidad interna), `BRepCheck_Analyzer.IsValid() == True`, 0 bordes libres (`ShapeAnalysis_FreeBounds`), volumen positivo.
3. **Fiel a los bytes**: todo vértice de la teselación decodificada queda a `≤ 1e-3 mm` de la superficie del sólido OCCT, y el volumen del sólido difiere del volumen firmado de la malla en `≤ 1e-6` relativo (sólidos solo-planos) o `≤` cota de error de cuerda declarada (sólidos con caras curvas).

**Fidelidad contra CATIA nativo (segunda cifra)**: sobre TR-1700 (9 `.stp`, 20,669 sólidos, 443,565 caras: 76.1% `PLANE`, 21.5% `CYLINDRICAL_SURFACE`, 0.91% `TOROIDAL`, 0.80% `CONICAL`, 0.08% `SPHERICAL`, 0.43% `B_SPLINE_SURFACE_WITH_KNOTS`), emparejando por instancia (ley R de W9) y cara por cara: `% de caras emparejadas`, `% de sólidos completos`, error relativo de volumen y criterio #83 (`> 50%` caras en `≥ 5/9` STEP).

**Regla de higiene del split**: todo diseño, ajuste y depuración corre **exclusivamente sobre `split == "dev"` (925 cerradas + 324 abiertas)** y TR-1700. Held-out v1 (49 cerradas) solo entra en la corrida final de Ola 6. **Held-out v2 nunca se abre.**

---

## 2. Perfil de los 3 modelos y política de enrutamiento

Investigación verificada (2026-12-06) + IDs exactos de `orchestrator_capabilities`:

| Modelo | Target exacto en `delegate_task` | Fortalezas clave (benchmarks) | Debilidades / trampas a evitar | Tareas ideales en este proyecto |
| :--- | :--- | :--- | :--- | :--- |
| **DeepSeek V4.1 Flash 1017** | Primario (plantilla nativa DeepSeek): `providerInstanceId: "acpRegistry_deepseek_harness"`, `model: '["opencode-go","deepseek-v4.1-flash"]'`, `options: [{"id":"reasoning_effort","value":"max"}]` (o `"high"`).<br>Alternativa OpenCode Go: `providerInstanceId: "opencode"`, `model: "opencode-go/deepseek-v4.1-flash"`, `options: [{"id":"variant","value":"max"}]`. | **El mejor programador y depurador de los 3**: DeepSWE v1.1 **~77.0** (+10.6 vs Savant, +13.6 vs GLM), Terminal-Bench 4.0 **~42.3**, NL2Repo **~68.2**, Apex v1.1 **~72.1**. Excelente en matemática aplicada, iteración CLI/tests y depuración de fallos sutiles. | Tiende a ser verboso si no se le pide concisión; la versión `1017` omite plantilla Jinja estándar y requiere el encoding oficial de DeepSeek (por eso preferimos `acpRegistry_deepseek_harness`). Consume cuota OpenCode Go → reservar para el núcleo difícil. | **Matemática, topología B-Rep y fixes de raíz**: `surface_fit.py` (LM planos/cilindros/conos/esferas/toros + B-spline), `exact_solid.py` (topología pinch-safe, refit de esquinas, curvas $S_1 \cap S_2$, periódicos 360°), `cp-09` (fixes OCCT) y `cp-11` (pulido fidelidad). |
| **SubQ Savant 1.4 Free** | `providerInstanceId: "opencode"`, `model: "opencode/subq-savant-1.4-free"` (o `"opencode-go/subq-savant-1.4-free"`), `options: [{"id":"variant","value":"high"}]` (o `"max"`). | **Gratis esta semana** · **4M tokens de contexto** (Subquadratic Sparse Attention) con caché rapidísimo (**~1.5 s TTFT cacheado**), **92.6% RULER @ 4M** (sin *lost-in-the-middle*), **84.5% AA-LCR** (síntesis multi-documento), **92.4% GPQA Diamond**, DeepSWE **~66.4**. | Prefill frío lento (10–45 s si se llena >1M sin caché); razonamiento siempre activo (no desactivable); menor precisión que DeepSeek 1017 en debugging iterativo complejo; la semana gratis tiene límites de mensajes/rate limit (~500 msgs iniciales) → **evitar sesiones de 80 micro-turnos**; leer archivos completos en lote al inicio para explotar el caché! | **Refactors multi-archivo masivos, oráculos/censos, forense de logs y auditoría**: `cp-01` (9 STEP CATIA + W9), `cp-02` (`face_id` cruzando `composite.py` de 4,239 líneas + `export.py` + `facets.py` + `seebody_gp.py` en caché), `cp-03` (auditoría H1 + techo), `cp-10` (matcher TR-1700), forense de JSONLs de rechazos y auditoría CSV↔prosa de PRs. |
| **GLM-5.3-Flash (Coding Plan)** | `providerInstanceId: "acpRegistry_zcode"`, `model: "account:zai-individual-coding-plan\\GLM-5.3-Flash"`, `options: [{"id":"mode","value":"yolo"}, {"id":"thought","value":"high"}]` (o `"max"`). | **Pool independiente de cuota (ventanas móviles de 5 h con resets, ya pagado)**. 1M contexto, DeepSWE **~63.4**, AutomationBench **~48.8**, excelente en bucles de herramientas acotados, scripts Python deterministas y tests con especificaciones cerradas. | Menos fiable en algoritmos geométricos nuevos o debugging abierto largo (olvida contexto en sesiones muy largas no estructuradas); razonamiento siempre activo; ZCode suele disparar `429/3008` al solapar >1 turno ZCode simultáneo. | **Infraestructura, harnesses, baterías de tests, corridas de corpus y fitness**: `cp-00` (preflight + contrato + validador OCCT + 8 fixtures), `cp-07b` (corpus runner resumible), suites adversariales de estrés (`cp-04b`, `cp-10b`), corridas corpus `dev` (`cp-07c`, `cp-08b`), `cp-12` (fitness no-gate) y `cp-13` (cierre). |
| **Gemini 4 Neon (XHigh / extra)** | `providerInstanceId: "antigravity"`, `model: "gemini-4-neon"`, `options: [{"id":"thought_level","value":"xhigh"}]`. | **Máxima profundidad de arquitectura, análisis forense y descubrimiento de tareas**: ideal para razonar sobre taxonomías de fallo OCCT, desgloses TR-1700, oportunidades de decodificación binaria (`33 32`/`33 33`/`33 37`/`33 38`/`a5 03 34`/`E5 0xe7`) y diseño de algoritmos geométricos. | Uso selectivo (`0..1` a la vez, solo lectura/diseño) para maximizar apalancamiento estratégico sin reemplazar el trabajo pesado del enjambre. | **Scout / Arquitecto de nuevas tareas (`dyn-*`)**: tras cada hito de datos (`cp-03`, `cp-07d`, `cp-08b`, `cp-10` o mesetas), inspecciona evidencia medida y propone tareas nuevas acotadas y priorizadas por ROI para el enjambre. |

### Control adaptativo de throughput (AIMD por pool) y guardrails físicos en `gallifrey` (23 GiB RAM, 12 cores)

En lugar de congelar un número fijo de agentes, el orquestador mantiene y ajusta dinámicamente la concurrencia `max_concurrent[pool]` en `~/.local/state/catpart-parser/coding-plan/state.json`:

| Pool | Arranque | Techo dinámico | Regla de ajuste AIMD |
| :--- | :---: | :---: | :--- |
| `glm` (`GLM-5.3-Flash`, ZCode) | **1** | **1** (sondeo cauteloso a `2` solo si no se solapan turnos pesados) | Ante `3008` → fijar `1` de inmediato. Ante `1005` / cuota 5h → pausar pool (`0`) y programar wake automático con `schedule_task` tras el reset de 5 h. |
| `savant` (`SubQ Savant 1.4 Free`, OpenCode) | **1** | **3** | +1 tras 2 completados limpios consecutivos si hay tickets disjuntos/livianos y `MemAvailable ≥ 6 GiB`; -1 + backoff (`5→10→20→40 min`) ante `429` o throttling de la semana gratis. |
| `deepseek` (`DeepSeek V4.1 Flash 1017`, DeepSeek Harness / OpenCode Go) | **1** | **2** | +1 tras 2 completados limpios consecutivos si hay tickets de núcleo/fixes en archivos disjuntos y `MemAvailable ≥ 6 GiB`; -1 + backoff ante `429`/throttle; fallback entre `acpRegistry_deepseek_harness` y `opencode`. |
| `neon-xhigh` (`Gemini 4 Neon`, `thought_level=xhigh`) | **0** | **1** | Bajo demanda en hitos de datos o mesetas para diseñar nuevas tareas `dyn-*` (solo lectura/análisis, `MemoryMax=4G`). |

**Invariantes físicos y operativos (no negociables)**:
1. **Concurrencia global segura**: el total de subagentes activos puede escalar dinámicamente entre **2 y 5 simultáneos** a través de los pools **solo si**:
   - **Procesos pesados en RAM/CPU**: máximo **1 proceso pesado a la vez** (`MemoryMax=8G`, `CARGO_BUILD_JOBS=2`: `cargo`, `check.sh`, corrida corpus, OCCT sobre STEP grande), o máximo **2** si `MemAvailable ≥ 14 GiB` y ambos llevan `MemoryMax=6G`. Los slots restantes ejecutan trabajo liviano (`MemoryMax=4G`: edición, tests unitarios, análisis, auditoría, scout).
   - **Reserva mínima de memoria**: nunca lanzar un nuevo delegado si `MemAvailable < 4 GiB`. Si ocurre un OOM (`exit 137` / `Killed` / `oom-kill`), bajar concurrencia global a **1 pesado + 0 livianos** hasta cerrar un ticket limpio y reducir tamaño de lote / `MemoryMax`.
   - **Propiedad de archivos disjunta**: todos los delegados con escritura corren con `isolation: "worktree"` en ramas `fleet/<ticket-id>` sobre archivos disjuntos.
   - **Escalonado intra-pool**: dejar `≥ 30–60 s` entre lanzamientos dentro del mismo pool (no lanzar ráfagas simultáneas contra el mismo proveedor).
2. **Exprimir cada ventana de 5 h de GLM-5.3-Flash sin frenar el pipeline**:
   - Mientras GLM tenga cuota en su ventana de 5 h, mantenerlo siempre ocupado con tickets listos de infraestructura, tests, estrés, corridas corpus, auditorías mecánicas o tareas `dyn-*` bien especificadas.
   - Al agotarse la ventana de 5 h (`1005` / quota limit): pausar solo el pool `glm`, guardar estado en `state.json` y programar un `schedule_task` de reactivación para el reset de 5 h (p. ej. +5 h 05 min, o más temprano si el error indica la hora exacta de reset), mientras `savant` y `deepseek` continúan avanzando.
3. **Aprovechar la semana gratis de SubQ Savant 1.4 Free**:
   - Priorizar sus tickets fuertes (`cp-01`, `cp-02`, `cp-03`, `cp-10`) y delegarle **toda auditoría forense de JSONL y revisión de PRs/CSVs** mientras dure la semana gratis.
   - Si Savant 1.4 Free devuelve rate limit o tope de mensajes de la semana gratis: bajar su concurrencia con backoff y, si persiste agotado, re-enrutar el ticket a DeepSeek 1017 o GLM-5.3-Flash según complejidad.
4. **Escalación inteligente ante fallos**:
   - Si un ticket asignado a GLM-5.3-Flash o Savant 1.4 Free falla 1 intento por complejidad matemática/topológica (p. ej. fallo persistente de `BRepCheck_Analyzer`), **no quemar el 2.º intento en el mismo modelo**: diagnosticar la causa raíz (directamente o vía scout Neon XHigh) y escalar el re-despacho a **DeepSeek V4.1 Flash 1017 (`reasoning_effort=max`)**.

---

## 3. Las 7 palancas de arquitectura (diseñadas por adelantado para subir % y fidelidad)

1. **6 superficies completas en orden de Occam** (`PLANE` → `CYLINDRICAL` → `CONICAL` → `SPHERICAL` → `TOROIDAL` → `B_SPLINE_SURFACE_WITH_KNOTS` decodificada de `a5 03 34` / `E5 0xe7`): cubrir el 1.8% de caras no plano/cilindro casi duplica la tasa de sólidos completos ($0.976^{30}\approx 48\%$ vs $0.994^{30}\approx 83\%$).
2. **Ajuste numérico centrado + Levenberg-Marquardt + semillas de caras vecinas**: vértices únicos centrados al centroide en `float64` (evita cancelación en piezas a `X = -4682 mm` de TR-1700), Gram ponderada por área², **semillas de eje desde normales de planos vecinos y sus productos cruz $\hat{n}_1 \times \hat{n}_2$** (resuelve filetes estrechos de pocas tiras), refinamiento LM y confirmación contra `33 37` (`fitted → decoded`).
3. **Canal `face_id` desde bytes (clave contra transiciones tangentes G1)**: opt-in `track_faces=False` por defecto (0 cambio en PLY ni paridad Rust `3,266/3,266`) en `facets.py`, `composite.py` (incluyendo propagación de `rec_id` en `_e0b_dup_pin` — 674/948 partes — y `_apply_unordered_dedup`) y `seebody_gp.py` (26 partes). Limpieza controlada (`record-subsplit` solo si falla ajuste y hay arista `>15°`; `record-merged` para co-superficies adyacentes).
4. **Consistencia vértice–arista–superficie para `BRepCheck_Analyzer`**:
   - Re-proyección de esquinas a $S_1 \cap S_2 \cap S_3$ (3×3 exacto para planos; Gauss-Newton para cuádricas → `< 1e-11 mm`).
   - Curvas analíticas (`LINE`, `CIRCLE`, `ELLIPSE` con validación de sentido de arco por punto medio de malla, incluyendo coaxiales `CYL∩CONE`, `CYL∩TORUS`, `CONE∩TORUS`, `SPHERE∩CYL`) **+ fallback `B_SPLINE_CURVE_WITH_KNOTS` cúbica proyectada a $S_1 \cap S_2$** (taladros cruzados `CYL∩CYL`, filetes oblicuos).
   - Esqueleto STEP AP214 completo (`ADVANCED_BREP_SHAPE_REPRESENTATION`, 3 unidades `MM`/`RADIAN`/`STERADIAN`, `UNCERTAINTY = 1.E-5` calibrada contra CATIA).
5. **Topología a prueba de casos reales**: extracción de bordes por abanico local de triángulos (inmune a *pinch vertices*), tabla global canónica de aristas compartidas, clasificación outer/inner por área 2D con signo, manejo de periódicos 360° (y corte meridiano si hay agujeros laterales), y partición multi-shell (`BREP_WITH_VOIDS` vs múltiples `MANIFOLD_SOLID_BREP`, rescatando además cuerpos cerrados dentro de las 324 partes dev abiertas).
6. **Validador OCCT persistente en lote**: un proceso hijo persistente de `~/.local/share/catpart-occ/bin/python` por lote (10×–20× más rápido que arranques fríos) devolviendo los códigos exactos `BRepCheck_Status`.
7. **Bucle forense guiado por taxonomía**: tras Ola 3 y Ola 4, **SubQ Savant 1.4 Free** ingiere el JSONL completo de fallos en su contexto de 4M, clasifica los patrones raíz, nosotros diseñamos el fix y **DeepSeek V4.1 Flash 1017** lo implementa.

---

## 4. Cola multimodelo de 6 olas (19 tickets coordinados, 0 colisiones de archivos)

| Ola | Carril | Ticket | Modelo asignado | Propósito y entregables |
| :--- | :---: | :--- | :--- | :--- |
| **0** | A | `cp-00-preflight-and-contract` | **GLM-5.3-Flash** (`high`) | Preflight `gallifrey` + venv OCCT + `exact_types.py` + validador OCCT persistente `exact_step_validate.py` + 8 fixtures AP214 golden |
| **0** | B | `cp-01-oracle-reader-and-join` | **SubQ Savant 1.4 Free** (`high`) | Catálogo streaming de los 9 STEP CATIA + join W9 ley R + convenciones CATIA (`UNCERTAINTY`, 360°) + techo del oráculo (`step_oracle_catalog.py` + CSVs) |
| **1** | A | `cp-02-face-id-sidechannel` | **SubQ Savant 1.4 Free** (`max`) | Canal `face_id` + normal almacenada opt-in (`track_faces=False`) en `facets.py`, `composite.py` (4.2k líneas en caché, incl. `dup-pin`/`dedup`), `seebody_gp.py` y `export.py` |
| **1** | B | `cp-07b-corpus-runner-scaffold` | **GLM-5.3-Flash** (`high`) | Harness streaming `exact_step_corpus_run.py` (`--split dev`, JSONL incremental `--resume`, lote OCCT persistente, CSV de taxonomía de rechazos) + tests |
| **1** | A | `cp-03-h1-audit-and-ceiling` | **SubQ Savant 1.4 Free** (`high`) | Auditoría H1 en una pasada `dev` (925 cerradas + 324 abiertas) + join TR-1700 + **predicción pre-registrada publicada antes del emisor** |
| **2** | A | `cp-04-surface-fit-planes-cylinders` | **DeepSeek V4.1 Flash 1017** (`max`) | `surface_fit.py` (planos centrados, cilindros LM con semillas vecinas, confirmación `33 37`, `refine_face_groups` sub-split/merge) + tests base |
| **2** | B | `cp-04b-surface-fit-stress-and-probe` | **GLM-5.3-Flash** (`high`) | Tras merge de `cp-04`: suite adversarial (`X=5000mm`, filetes 30°, negativos) + corrida diagnóstica de `surface_fit` en 925 `dev` |
| **2** | A | `cp-05-surface-fit-quadrics-and-bspline` | **DeepSeek V4.1 Flash 1017** (`max`) | Conos, esferas, toros (LM + Plücker + semillas vecinas) + `surface.decode_exact_surfaces` + matcher B-spline decodificada |
| **3** | A | `cp-06-exact-topology-and-planar-step` | **DeepSeek V4.1 Flash 1017** (`max`) | `exact_solid.py`: multi-shell/voids, bordes pinch-safe, tabla global aristas/vértices, refit 3×3/GN, outer/inner, escritor AP214 plano (validado OCCT) |
| **3** | A | `cp-07a-exact-solid-cylinders-and-curves` | **DeepSeek V4.1 Flash 1017** (`max`) | Cilindros + `CIRCLE`/`ELLIPSE`/`LINE` (verificación de arco) + `B_SPLINE_CURVE_WITH_KNOTS` $S_1 \cap S_2$ + periódicos 360° |
| **3** | B | `cp-07c-wave3-corpus-run` | **GLM-5.3-Flash** (`high`) | Conectar `exact_solid.py` a `exact_step_corpus_run.py`, correr 925 `dev` con OCCT (**rompe 0/1,436!**) y emitir CSV de taxonomía |
| **3** | B | `cp-07d-wave3-forensics` | **SubQ Savant 1.4 Free** (`high`) | Leer JSONL completo de rechazos + código en contexto 4M cacheado → dossier forense agrupado por `BRepCheck_Status` / causa raíz |
| **4** | A | `cp-08-exact-solid-quadrics-and-bspline` | **DeepSeek V4.1 Flash 1017** (`max`) | Conos, esferas, toros, `B_SPLINE_SURFACE_WITH_KNOTS` decodificadas y aristas coaxiales `CIRCLE` en `exact_solid.py` |
| **4** | B | `cp-08b-wave4-corpus-run-and-forensics` | **GLM-5.3-Flash** (`high`) → **Savant 1.4 Free** (`high`) | Corrida corpus `dev` (925 cerradas + componentes cerrados en 324 abiertas) con GLM + dossier forense 4M con Savant |
| **4** | A | `cp-09-top-rejection-fixes` | **DeepSeek V4.1 Flash 1017** (`max`) | **Guiado por datos**: fix quirúrgico diseñado por nosotros contra las 2–3 mayores causas de rechazo de Ola 4 (+ re-corrida con GLM) |
| **5** | A | `cp-10-catia-fidelity-matcher` | **SubQ Savant 1.4 Free** (`max`) | Emparejador cara-a-cara y sólido-a-sólido contra los 9 STEP CATIA (`step_oracle_fidelity.py`), clasificación de caras sin pareja y evaluación #83 |
| **5** | B | `cp-10b-matcher-tests-and-audit` | **GLM-5.3-Flash** (`high`) | Suite sintética positiva/negativa del matcher + verificación mecánica CSV↔prosa |
| **5** | A | `cp-11-fidelity-polish` *(opcional)* | **DeepSeek V4.1 Flash 1017** (`max`) | Si `cp-10` muestra margen claro: upgrades `decoded` (`33 32`/`33 33`/`33 37`/`33 38`), calibración parámetros y B-splines |
| **6** | A+B | `cp-12` + `cp-13` + auditoría final | **GLM-5.3-Flash** (`high`) + **Savant 1.4 Free** (`high`) | `cp-12`: `exact_step` no-gate en `catpart-fitness`; `cp-13`: `check.sh` + corrida final (dev + held-out v1) + nota de cierre + Issue #83; Savant audita cifras CSV↔prosa |

---

## 5. Especificaciones técnicas pre-diseñadas por ticket

### `cp-00-preflight-and-contract` *(GLM-5.3-Flash, `thought=high`)*
- **Preflight**: `free -m`, verificar `.venv/bin/python`, verificar/crear `~/.local/share/catpart-occ` (`uv venv -p 3.12` + `cadquery-ocp`), comprobar `/home/alan/dev/catpart-corpus` y `~/.local/state/catpart-parser/w9-sub`, y correr `RUSTC_WRAPPER= bash scripts/check.sh` bajo `MemoryMax=8G` y `CARGO_BUILD_JOBS=2`.
- **`src/catpart/brep/exact_types.py`** (stdlib puro, `@dataclass(frozen=True)`):
  - `ALLOWED_ENTITIES`, `FACE_GROUP_PROVENANCES = {"record","record-merged","record-subsplit","segmented"}`, `SURFACE_PROVENANCES = {"decoded","fitted"}`.
  - `FaceGroup(face_id, component_id, triangles, provenance, stored_normal=None, source_marker=None, source_offset=None, rgb=None)`.
  - `FaceSurface(entity, params, same_sense, provenance, rms_mm, max_mm, curve_confirmed=False)` con esquemas de `params` fijados (`PLANE` usa `origin` proyectado del centroide + `normal` unitaria; `CONICAL_SURFACE` usa `radius >= 0`, `0 < semi_angle < pi/2`, eje hacia radio creciente).
  - `SolidValidation(...)` incluyendo `occt_statuses: tuple[str, ...]` y `refusal: str | None`.
- **`scripts/triage/exact_step_validate.py`**: modo single + modo batch con **worker OCCT persistente** (JSON-lines stdin/stdout, reinicio automático por límite RSS o crash), implementando Regla 1 (léxica/procedencia), Regla 2 (`STEPControl_Reader` + `BRepCheck_Analyzer` + extracción exacta de `BRepCheck_Status` + `ShapeAnalysis_FreeBounds` == 0 + volumen > 0) y Regla 3 (distancia de **todos** los vértices de malla `<= 1e-3 mm` + error relativo de volumen `<= 1e-6` en planos o `<=` cota de cuerda declarada).
- **`tests/test_exact_step_validate.py`**: 4 fixtures AP214 positivos (cubo, placa con agujero cuadrado, cilindro 360° con 2 lazos `CIRCLE`, placa con agujero redondo `same_sense=.F.`) + 4 negativos (cubo abierto, vértice desplazado `0.01 mm`, STEP modo `facet`, cara invertida).

### `cp-01-oracle-reader-and-join` *(SubQ Savant 1.4 Free, `variant=high`)*
- **`scripts/triage/step_oracle_catalog.py`**: lectura streaming uno por vez de los 9 `.stp` de `w9-sub` bajo `MemoryMax=8G`; extrae por `MANIFOLD_SOLID_BREP` / `BREP_WITH_VOIDS`: producto, `UNCERTAINTY_MEASURE_WITH_UNIT`, unidad, caras por tipo y parámetros exactos, convención CATIA de cilindros 360° (1 cara vs 2 medias caras 180°), join con `p32_w9_step_oracle_join.py` (ley R + `JOIN_SCALES`), y volumen OCCT acotado.
- **Entregables**: `docs/evidence/2026-12-0X-catia-step-oracle-ceiling.md`, `docs/evidence/data/catia-step-oracle-summary.csv`, `docs/evidence/data/catia-step-oracle-join.csv`, JSONL en `~/.local/state/catpart-parser/exact-step/oracle_solids.jsonl`, `--selftest`.

### `cp-02-face-id-sidechannel` *(SubQ Savant 1.4 Free, `variant=max`)*
- **Instrucción especial para aprovechar caché 4M**: leer al inicio en un solo lote `facets.py`, `composite.py`, `seebody_gp.py`, `export.py` y `exact_types.py`.
- Añadir `track_faces: bool = False` opt-in en `composite.py` (`_triangulate`, `_e0b_dup_pin` llevando `(rec_id, kind, normal, loop)`, `_apply_unordered_dedup`, `decode_composite_store`, `_decode_per_rep`, `_decode_mixedwrite`, `_decode_multiregion`, `decode_raw_array`), `facets.decode_soup_with_faces`, `seebody_gp.SeeBodyScan.tri_face_ids`, y `export.export_mesh_with_faces` (dividiendo cada `face_id` en componentes conexos por arista → `FaceGroup(..., provenance="record")`).
- **`tests/test_face_id_sidechannel.py`**: prueba igualdad bit-a-bit de `(summary, vertices, triangles)` frente a `_export_data` en todos los fixtures y cubre `dup-pin`, `extended`, `dedup` y `seebody_gp`.

### `cp-07b-corpus-runner-scaffold` *(GLM-5.3-Flash, `thought=high`)*
- **`scripts/triage/exact_step_corpus_run.py`**: CLI streaming sobre manifest (`--split dev`, `--limit`, `--resume`, `--out-jsonl`, `--taxonomy-csv`, `--occ-python`, `--workers 1`), conecta cualquier callable emisor `(path) -> ExactStepExport` al validador OCCT persistente en lotes de 25 partes, captura tiempos, memoria, conteos por superficie/procedencia y genera CSV de taxonomía de rechazos. Incluye `--selftest` y `tests/test_exact_step_corpus_run.py` sobre fixtures sintéticos.

### `cp-03-h1-audit-and-ceiling` *(SubQ Savant 1.4 Free, `variant=high`)*
- **`scripts/triage/exact_step_h1_census.py`**: una sola pasada `dev` (925 cerradas + 324 abiertas) midiendo H1 por marcador (`0x4c/4a/49/42/47/4f/5-byte/41/44/seebody`), ratio vs `catia-step-oracle-join.csv`, **predicción pre-registrada** (100% planas / planas+cilíndricas / 5 analíticas / presencia `a5/E5`), y censo de componentes cerrados dentro de las 324 abiertas. Compromete nota + CSVs en `docs/evidence/`.

### `cp-04-surface-fit-planes-cylinders` *(DeepSeek V4.1 Flash 1017, `reasoning_effort=max`)*
- **`src/catpart/brep/surface_fit.py`** (stdlib puro):
  - `fit_plane_group`: centrado al centroide, normal PCA ponderada por área, orientación desde winding, chequeo `stored_normal` → `decoded` si coincide dentro de `1e-5 rad` y `max_mm <= max(1e-4, 5e-7 * coord_mag)` y `<= 1e-3 mm`.
  - `fit_cylinder_group`: vértices únicos centrados, Gram $\sum c_t c_t^T$, semillas de `neighbor_axes` (normales de planos vecinos y $\hat{n}_i \times \hat{n}_j$), 5-param LM en `(dθ1, dθ2, du1, du2, dR)`, guardas anti-falso-positivo (`1e-4 < R <= 50*diag`, mejora estricta sobre plano), confirmación contra `33 37` (`decoded`), cálculo de `same_sense`.
  - `refine_face_groups`: sub-split `>15°` solo para grupos que fallan ajuste (`record-subsplit`), y fusión co-superficie adyacente (`record-merged`, con toggle `merge_cosurface`).
- **`tests/test_surface_fit.py`** + **`cp-04b`** (GLM-5.3-Flash: estrés `X=5000mm`, filetes 30°, negativos + corrida diagnóstica en 925 `dev`).

### `cp-05-surface-fit-quadrics-and-bspline` *(DeepSeek V4.1 Flash 1017, `reasoning_effort=max`)*
- Extensión de `surface_fit.py`:
  - `fit_cone_group` (6-param LM sobre $(\rho - r_0)\cos\alpha - h\sin\alpha$, normalizado `r0 >= 0`, `0.005 < semi_angle < pi/2 - 0.005`).
  - `fit_sphere_group` (Kasa centrado → 4-param LM).
  - `fit_torus_group` (semillas de ejes vecinos + estimador Plücker → Kasa 2D en `(h, rho)` → 7-param LM, guardas estrictas anti-cilindro/anti-esfera).
  - `surface.decode_exact_surfaces(data)` (solo lectura) + `match_decoded_bspline_group` (filtro bbox + Newton 2D `(u, v)` sobre todos los vértices → `B_SPLINE_SURFACE_WITH_KNOTS`, `decoded` si `max_mm <= 1e-3 mm`).
  - `fit_all_faces` en 2 pasadas (planos → semillas vecinas para cuádricas → B-splines).
- **`tests/test_surface_fit_quadrics.py`**.

### `cp-06-exact-topology-and-planar-step` *(DeepSeek V4.1 Flash 1017, `reasoning_effort=max`)*
- **`src/catpart/brep/exact_solid.py`** (no toca modos `facet`/`exact` de `step_export.py`):
  - `extract_closed_components` (componentes cerrados+manifold+orientados + detección de cavidades `BREP_WITH_VOIDS` vs múltiples `MANIFOLD_SOLID_BREP`).
  - `extract_face_boundary_loops` (encadenamiento por abanico de triángulos, inmune a pinch vertices).
  - `build_shell_topology`: tabla global canónica de aristas y vértices `{F, G}`, refit analítico de vértices esquina (3×3 `float64` / Gauss-Newton, fail-closed si desplazamiento `> 2e-3 mm`), clasificación outer/inner por área 2D con signo.
  - `render_exact_solid_step`: AP214 completo válido para OCCT (unidad `MM` caller-supplied anotada U2 0/108, `UNCERTAINTY` calibrada, procedencia en cada `ADVANCED_FACE`).
- **`tests/test_exact_solid_planar.py`**: cubo, prisma en L, placa 1 y 2 agujeros, `BREP_WITH_VOIDS`, 2 cuerpos, pinch vertex — todos pasando OCCT real.

### `cp-07a-exact-solid-cylinders-and-curves` *(DeepSeek V4.1 Flash 1017, `reasoning_effort=max`)*
- `fit_edge_curve`: `PLANE∩PLANE` (`LINE`), `PLANE∩CYLINDER` (`CIRCLE`/`ELLIPSE`/`LINE` con verificación de sentido por punto interior $M$), y **fallback general $S_1 \cap S_2$** (`B_SPLINE_CURVE_WITH_KNOTS` cúbica clamped con proyección Newton a $S_1 \cap S_2$ y refinamiento adaptativo `< 5e-5 mm`).
- Periódicos 360° (1 cara si 2 lazos cerrados; corte meridiano en 2 caras ~180° si hay agujeros laterales) + desempaquetado `(\theta, h)`.
- **`tests/test_exact_solid_cylinders.py`** (cilindro, placa con agujero redondo, corte oblicuo `ELLIPSE`, bloque con filete 90°, cruce en T `CYL∩CYL` con `B_SPLINE_CURVE` — todos pasando OCCT real).
- Seguido de **`cp-07c`** (GLM-5.3-Flash: primera corrida 925 `dev` con OCCT) y **`cp-07d`** (SubQ Savant 1.4 Free: dossier forense 4M del JSONL de rechazos).

### `cp-08`, `cp-08b`, `cp-09` *(Ola 4 — Cuádricas, B-splines y Fixes guiados por datos)*
- `cp-08` (**DeepSeek 1017 `max`**): `CONICAL_SURFACE`, `SPHERICAL_SURFACE`, `TOROIDAL_SURFACE`, `B_SPLINE_SURFACE_WITH_KNOTS` (y `RATIONAL_B_SPLINE_SURFACE`), aristas coaxiales `CIRCLE` + tests OCCT reales.
- `cp-08b` (**GLM-5.3-Flash** + **Savant 1.4 Free**): corrida corpus `dev` (925 cerradas + componentes cerrados de 324 abiertas) + dossier forense 4M.
- `cp-09` (**DeepSeek 1017 `max`**, blueprint redactado por nosotros desde el dossier de Savant): corrige las 2–3 mayores causas de rechazo + re-corrida corpus con GLM.

### `cp-10`, `cp-10b`, `cp-11` *(Ola 5 — Fidelidad CATIA TR-1700 y criterio #83)*
- `cp-10` (**SubQ Savant 1.4 Free `max`**): `scripts/triage/step_oracle_fidelity.py` (transform W9 ley R + escalas, emparejamiento por tipo/parámetros en bandas `1e-6 rad` y `1e-4 rad`/`1e-3 mm`, reporte transparente 1:1 vs medios cilindros CATIA, volumen, clasificación de caras sin pareja, veredicto #83 `>50%` en `≥5/9` STEP).
- `cp-10b` (**GLM-5.3-Flash `high`**): `tests/test_step_oracle_matcher.py` (positivos/negativos) + chequeo CSV↔prosa.
- `cp-11` (**DeepSeek 1017 `max`**, opcional): pulido de fidelidad (upgrades `decoded` con `33 32`/`33 33`/`33 37`/`33 38`, parámetros y B-splines).

### `cp-12` y `cp-13` *(Ola 6 — Fitness no-gate, cierre e Issue #83)*
- `cp-12` (**GLM-5.3-Flash `high`**): añadir `exact_step` aditivo y no-gate a `src/catpart/fitness/runner.py` y `src/catpart/schema/fitness-report-v0.json` (`null` si no existe venv OCCT) + `tests/test_fitness_exact_step.py`.
- `cp-13` (**GLM-5.3-Flash `high`** + auditoría **Savant 1.4 Free `high`**): `RUSTC_WRAPPER= bash scripts/check.sh`, corrida `catpart-fitness` final (dev + held-out v1), nota `docs/evidence/2026-12-0X-exact-step-coding-plan-close.md` auditada cifra a cifra contra CSVs, y actualización del Issue #83.

---

## 6. Plantillas de brief por modelo (`delegate_task`)

### Base común obligatoria en todo brief
```text
Repo: /home/alan/dev/catpart-parser (worktree aislado desde origin/main).
Rama nueva: fleet/<ticket-id> (empuja solo a tu rama, NUNCA a main).
Objetivo: subir exact STEP solids (hoy 0/1,436) y fidelidad contra CATIA nativo; métrica en docs/agents/exact-step-coding-plan-2026-12-06.md §1.
Ticket: <ID y especificación cerrada de §5>.
Entregable único: <lista exacta de archivos>.
Aceptación medible: <criterios y comandos>.
STOP: al cumplir la aceptación, o tras 2 intentos fallidos → nota de negativo con evidencia.

REGLAS DE MEMORIA Y GATE (gallifrey, 23 GB RAM):
1. Primer comando: `free -m` (reporta MemAvailable al final).
2. Comandos pesados (corpus, OCCT STEP grande, cargo, check.sh):
   `systemd-run --user --scope -p MemoryMax=8G -p MemorySwapMax=0 <cmd>` y `CARGO_BUILD_JOBS=2`.
3. Corpus siempre `--split dev`, JSONL incremental y `--resume`. Nunca abrir held-out v2 ni commitear binarios CATIA.
4. Desarrollo rápido: `.venv/bin/pytest <tus tests> -q` y `.venv/bin/ruff check .`.
   Corre `RUSTC_WRAPPER= bash scripts/check.sh` UNA sola vez antes de empujar.
5. Toda cifra en prosa debe salir de un CSV comprometido (`docs/agents/dispatch-recipes.md`).
6. No termines sin commit empujado. Última línea: rama, SHA, MemAvailable, check.sh verde/rojo, cifra medida.
```

### Anexos específicos por modelo
- **Para SubQ Savant 1.4 Free**: *"Aprovecha tu ventana de 4M y el caché de prefijo: lee en bloque todos los archivos de contexto relevantes al inicio, sintetiza con precisión, evita cadenas largas de micro-turnos redundantes y mantén tus ediciones quirúrgicas."*
- **Para DeepSeek V4.1 Flash 1017**: *"Sé conciso en tu texto (sin rodeos); enfócate en precisión matemática, casos borde de `BRepCheck_Analyzer` e iteración directa contra tests unitarios y OCCT real."*
- **Para GLM-5.3-Flash (Coding Plan)**: *"Sigue exactamente las firmas, dataclasses y criterios del blueprint; no rediseñes contratos. Si un problema de OCCT/matemática no cede en 2 intentos, detente y reporta el error exacto para escalación."*
- **Para Gemini 4 Neon (XHigh / extra — Scout de nuevas tareas)**: *"Eres el arquitecto descubridor de tareas (solo lectura/diseño; no modifiques código). Analiza la evidencia medida (censos, taxonomías OCCT, fidelidad CATIA TR-1700 y módulos relevantes) y entrega de 2 a 5 tickets nuevos `dyn-NN-<slug>` ordenados por impacto esperado en `% de sólidos exactos` y `% de caras emparejadas`, cada uno con: causa raíz probada con evidencia, archivos exactos, diseño matemático/algorítmico cerrado, criterio de aceptación medible, riesgo de regresión y pool recomendado (`glm` / `savant` / `deepseek`)."*

---

## 7. Operación autónoma del Orquestador (Neon), creación dinámica de tareas y CI/merge

1. **Integración continua a `main` (autorizada 2026-12-06)**:
   - Por cada rama `fleet/<ticket-id>` entregada con commit y `check.sh` verde: abrir PR a `main` (`pull_request_create`), verificar revisión/CSV↔prosa si contiene nota de evidencia, esperar CI verde (`watch_pull_request`) y mergear a `main` (método estándar del repo, sin `--admin` ni bypasses).
   - Tras cada merge: hacer `git pull --ff-only` en el checkout raíz y podar worktree + rama del delegado (`git worktree remove` + `git branch -d`) inmediatamente (`dispatch-recipes.md`).
2. **Creación dinámica de tareas (`dyn-*`)**:
   - Los 19 tickets `cp-*` de §4 son el plan base, no una lista cerrada.
   - El orquestador puede crear, dividir, re-priorizar o retirar tickets `dyn-NN-<slug>` en `~/.local/state/catpart-parser/coding-plan/state.json` cada vez que los datos reales muestren:
     - Una causa de rechazo OCCT de alto volumen (`>2%` del split `dev`) no cubierta aún.
     - Una oportunidad de recuperación de sólidos cerrados dentro de las 324 partes `dev` abiertas.
     - Una mejora de fidelidad CATIA (upgrades `fitted → decoded` vía registros `33 32`/`33 33`/`33 37`/`33 38`/`a5 03 34`/`E5 0xe7`, parametrización de filetes, aristas compuestas o superficies B-spline).
     - Un cuello de botella de rendimiento/memoria en el validador o emisor que impida correr el corpus completo dentro del tope `MemoryMax=8G`.
   - En cada punto de inflexión (`cp-03`, `cp-07d`, `cp-08b`, `cp-10` o si 2 tickets seguidos dan `<1%` de avance), lanzar un delegado **Gemini 4 Neon (`thought_level: "xhigh"`)** para identificar las próximas tareas `dyn-*` de mayor apalancamiento.
3. **Disciplina de visibilidad y no-polling (`AGENTS.md` + T3 Code)**:
   - **Prohibido `invoke_subagent`**: todo subagente corre mediante `delegate_task` para tener tarjeta visible y control en tiempo real en T3 Code.
   - **Cero polling**: tras despachar delegados activos o activar `watch_pull_request`, seguir su `next` y terminar el turno para que las notificaciones reactivas despierten al orquestador.
   - **Auto-reanudación de cuota 5 h de GLM**: al recibir error de cuota 5 h (`1005` / quota exhausted) en `glm`, crear una tarea programada one-shot (`schedule_task` con `type: "once"`, `bindToCurrentThread: true`) para despertar al orquestador al cumplirse el reset de 5 h y rellenar de inmediato el pool de GLM.
4. **Estado persistente (`~/.local/state/catpart-parser/coding-plan/state.json`)**:
   - Registrar en cada turno: `pool_limits` (`glm`, `savant`, `deepseek`, `neon_xhigh`), `pool_status` (disponible / backoff_until / quota_reset_at), `last_mem_available_mb`, `active_delegates`, `backlog` (`cp-*` + `dyn-*`), `merged_prs`, y serie temporal de métricas (`exact_dev_solids`, `exact_heldout_v1_solids`, `tr1700_matched_faces_pct`, `tr1700_steps_gt50pct`).
