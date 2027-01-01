<div align="center">

# CARDIS

*CAD And Relative Dimensions In Solids*. Se publicó primero como catpart-parser.

**Lee archivos `.CATPart` y `.CATProduct` de CATIA V5 sin CATIA.**

Un lector libre y de código abierto del formato binario cerrado de CATIA:
una biblioteca de Python con herramientas de línea de comandos, y un visor
en el navegador hecho en Rust y WebAssembly.

[![CI](https://github.com/MadManJohnSmith/cardis/actions/workflows/ci.yml/badge.svg)](https://github.com/MadManJohnSmith/cardis/actions/workflows/ci.yml)
[![Licencia: AGPL-3.0 / Comercial](https://img.shields.io/badge/licencia-AGPL--3.0%20%2F%20Comercial-blue.svg)](LICENSE)
[![Python ≥ 3.11](https://img.shields.io/badge/python-%E2%89%A53.11-blue.svg)](pyproject.toml)

[**Abrir el visor**](https://madmanjohnsmith.github.io/cardis/viewer/viewer.html) ·
[Demo del submarino](https://madmanjohnsmith.github.io/cardis/viewer/viewer.html?flatAssembly=assets/s42/assembly.json) ·
[Sitio del proyecto](https://madmanjohnsmith.github.io/cardis/) ·
[English](README.md)

</div>

![El submarino TR-1700 S42 en el visor del navegador, armado con 756
archivos de piezas decodificados; la cámara gira un poco de lado a
lado](docs/readme-assets/viewer-demo.gif)

## El problema

CATIA V5 guarda los modelos en un formato binario sin documentar. Hoy solo
se pueden abrir con conversores de pago o con una licencia de CATIA. Este
proyecto lee el formato directamente, para que cualquiera que reciba un
archivo de CATIA pueda revisarlo, verlo y convertirlo. Cómo lo
desciframos: [Nuestro método](docs/architecture.md#our-method).

## Dónde estamos

[![L1 clean-parse (Dev)](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/MadManJohnSmith/cardis/gh-pages/fitness-latest.json)](https://github.com/MadManJohnSmith/cardis/blob/main/fitness/history.jsonl)

| Qué medimos | Resultado |
|---|---|
| Leer la estructura y los metadatos del archivo | **1,745/1,751** archivos (99.66%) |
| Exportar una malla 3D | **1,297/1,381** piezas (93.92%) |
| Exportar malla de piezas nunca usadas en el desarrollo | **292/319 (91.54%)** |
| El mismo resultado en Python, Rust y el navegador | **3,266/3,266** (Rust) · **1,442/1,442** (navegador) el 2026-11-29; una revisión de `main` (`b22f1561`) del 2026-12-25 encontró 1,381/1,381 piezas Dev iguales ([filas](docs/evidence/data/wasm-parity-b22f1561-dev.csv)). El visor se recompiló desde entonces; pendiente de una nueva revisión Dev |
| Construir sólidos CAD exactos (STEP, investigación) | **1,151/1,381** piezas (83.35%) |
| Reconocer los tipos de forma que guarda CATIA | **20 decodificados** de 23 tipos; 2 descartados, 1 aún abierto |
| Coincidir con las caras de CATIA en un modelo de referencia | **0/9** archivos (meta: 5) |

- Que una pieza pase la exportación significa que produjo una malla limpia,
  no completa: 48 piezas Dev que pasan declinaron geometría, y
  740 dependen de la inferencia `dup-pin` (uniones de aristas que el decodificador
  deduce en lugar de leer).
- Los sólidos exactos subieron de 530/1,381 (38.38%) el 2026-12-09, 609/1,381
  (44.10%) el 2026-12-13, 739/1,381 (53.51%) el 2026-12-22, y 886/1,381 (64.16%)
  y 938/1,381 (67.92%) en las dos corridas del 2026-12-23, y 962/1,381 (69.66%) el
  2026-12-24, 1,028/1,381 (74.44%) el 2026-12-25 y 1,151/1,381 (83.35%) en la
  última corrida completa, el 2027-01-01;
  la Wave 5 histórica midió 502 con una regla
  anterior.

<sub>Corridas: `20261226T015858Z-7b6820` (estructura y malla, 2026-12-26),
`20261129T180334Z-7897bb` (piezas nunca vistas), dyn-980 (sólidos exactos,
2027-01-01). La insignia se actualiza localmente con
`scripts/publish_fitness.py`, nunca en CI (ADR-0003). Cada cifra, con su
evidencia: [Resultados completos](docs/results.md).</sub>

## Qué hace

| Herramienta | Qué obtienes |
|---|---|
| [Visor en el navegador](https://madmanjohnsmith.github.io/cardis/viewer/viewer.html) | Suelta una pieza o un ensamble completo y míralo en 3D; no se sube nada |
| `cardis inspect` | La estructura y los metadatos del archivo en JSON |
| `cardis export` | Una malla 3D (PLY, STL, OBJ o GLB), archivo único o directorio por lotes (`--output-dir`, `-r`, `-j`), y un reporte de lo que se decodificó, se omitió o se dedujo |
| `cardis render` | Una vista previa PNG 2D (archivo único o directorio por lotes) y un resumen JSON |
| `cardis describe` | Un resumen legible: unidades, tamaño, operaciones, parámetros, instancias del ensamble |
| `cardis diff` | Qué cambió entre dos versiones de un archivo |
| `cardis assembly` | El grafo del ensamble de un `.CATProduct`: nodos, transformaciones, restricciones y piezas sin resolver |
| `cardis properties` | Área superficial de la malla, volumen verificado y centroide en JSON |

Los siete subcomandos también funcionan con `python -m catpart <subcomando>`.
Los alias de compatibilidad `cardis-*` y `catpart-*` siguen instalados para
`inspect`, `export`, `render`, `describe`, `diff` y `properties`; `cardis assembly` está
disponible mediante la CLI unificada `cardis` y `python -m catpart`. El paquete
de Python es `cardis` y el código lo importa como `catpart`.

Cómo encajan las piezas: [Cómo está hecho](docs/architecture.md). Referencia completa de banderas y API: [Referencia de CLI y API de Python](docs/cli-and-python.md).

## Pruébalo

```console
$ pip install cardis
$ cardis inspect model.CATPart                                 # estructura y metadatos
$ cardis export model.CATPart -o mesh.ply                      # malla 3D (PLY, STL, OBJ, GLB) + reporte
$ cardis export ./parts --format glb --output-dir out/ -r -j 4 # exportación por lotes de un directorio
$ cardis render model.CATPart -o preview.png                   # vista previa PNG 2D
$ cardis describe model.CATPart                                # resumen legible
$ cardis diff A.CATPart B.CATPart --json                       # qué cambió
$ cardis assembly model.CATProduct                             # grafo del ensamble
$ cardis properties model.CATPart                              # área superficial, volumen verificado, centroide
```

Necesita Python 3.11 o más reciente; ni CATIA ni licencia. O sin instalar
nada, suelta un archivo en el [visor](https://madmanjohnsmith.github.io/cardis/viewer/viewer.html).
Para trabajar en el código: [Cómo contribuir](CONTRIBUTING.md).

## Lo que aún falta

- **No es geometría CAD exacta.** La salida son triángulos. Los sólidos STEP
  exactos son una línea de investigación (1,151/1,381); el STEP que se exporta
  hoy es una malla de triángulos.
- **No es una herramienta de medición.** 48 piezas Dev que pasan declinaron
  geometría y 740 dependen de la inferencia `dup-pin`; solo dos piezas
  tienen una referencia independiente con qué compararse. Revisa el reporte
  de cada exportación.
- **Algunos archivos no tienen nada que mallar.** 84 piezas fallan (83 no
  exportan malla y 1 falla por triángulos degenerados); 48 de ellas no tienen
  ninguna superficie mallable. De las que sí exportan, 48 piezas Dev que pasan declinaron
  geometría que no se podía leer con seguridad.
- **Versiones antiguas y las más nuevas de CATIA.** R18 pasa el 48.3%; los
  archivos sin marcador de versión (154 de 240 solo tienen tokens V5R8–R14)
  pasan el 84.6%; de R25 en adelante hay pocos archivos de desarrollo, y de
  R33–R35 ninguno.
- **Los ensambles colocan piezas, pero no tienen geometría propia.** Las
  posiciones que el archivo no revela se marcan, nunca se inventan.
- **Sin árbol de operaciones ni edición.** No se recuperan los parámetros ni
  el historial de diseño, y los archivos son de solo lectura.

Detalles y evidencia de cada punto: [Resultados completos](docs/results.md).

## Hacia dónde va

- **A corto plazo:** cerrar la brecha en cada cifra publicada
  ([#798](https://github.com/MadManJohnSmith/cardis/issues/798)):
  llevar la exportación de mallas hacia su techo medido de 96.52%, más
  sólidos exactos, y coincidir con las caras de CATIA en el modelo de
  referencia ([#83](https://github.com/MadManJohnSmith/cardis/issues/83)).
- **A largo plazo:** un agente que pueda revisar, comparar, editar y crear
  archivos de CATIA ([#81](https://github.com/MadManJohnSmith/cardis/issues/81)).
  Comparar ya funciona; escribir archivos que CATIA acepte todavía no.
- **Más cobertura:** más archivos públicos de prueba y versiones más nuevas
  de CATIA ([#929](https://github.com/MadManJohnSmith/cardis/issues/929)).

Plan completo y estado: [Roadmap](docs/ROADMAP.md).

## Documentación

- [Resultados completos](docs/results.md): cada cifra, su corrida y su evidencia
- [Cómo está hecho](docs/architecture.md) y [Nuestro método](docs/architecture.md#our-method)
- [Referencia de CLI y API de Python](docs/cli-and-python.md): los siete subcomandos `cardis`, banderas de exportación y funciones públicas de `catpart`
- [Roadmap](docs/ROADMAP.md): fases, estado y plan a largo plazo
- [Cómo contribuir](CONTRIBUTING.md): instalación, pruebas y cómo elegir un issue
- [Documentación del formato](docs/format/README.md): el formato tal como se ha descifrado hasta ahora

La documentación enlazada está en inglés.

## Aviso legal

Ingeniería inversa con fines de interoperabilidad: no se usa código de
Dassault ni especificaciones filtradas. CATIA es una marca registrada de
Dassault Systèmes SE; este proyecto no está afiliado a Dassault Systèmes ni
cuenta con su respaldo.

## Licencia

Copyright © 2026 Alan Daniel Salas Parada.

CARDIS tiene licencia dual: puedes usarlo bajo la
[GNU AGPL-3.0-only](LICENSE), o bajo una
[licencia comercial](COMMERCIAL.md) para uso propietario o de código cerrado
sin las obligaciones copyleft de la AGPL. Para una licencia comercial,
escribe a alandanielsalas@gmail.com.

Corte de versiones: la v1.0 y todos los commits anteriores siguen
disponibles bajo Apache-2.0. Los commits desde el cambio de licencia en
adelante (versión 2.0.0.dev0) se licencian bajo AGPL-3.0-only o una
licencia comercial. Componentes de terceros:
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Contribuciones:
[CLA.md](CLA.md).
