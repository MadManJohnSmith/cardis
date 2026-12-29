"""Regression tests for Spanish localization and WCAG 3.1.2 / 4.1.2 markup.

Verifies:
- `site/es/index.html` marks the English acronym expansion with `lang="en"`.
- `site/es/results.html` wraps `No CNEXTINFOS marker` in `<span lang="en">`,
  marks `#doc-body` and `#toc` with `lang="en"`, and keeps Spanish loading/error
  states in `lang="es"` via `site/results.js`.
- `site/viewer/viewer.css` has no hardcoded English `::before` content on
  `.drop.compact` and toggles `.drop-compact-label` instead.
- `site/viewer/viewer.html` and `site/es/viewer.html` carry English and Spanish
  `.drop-compact-label` elements respectively.
- `site/viewer/i18n.js` exports `getLang`, `t`, and `formatNumber` as an ES
  module providing Spanish translations for dynamic labels, `aria-label`s,
  and `title` tooltips without mutating the DOM.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"


def test_es_index_marks_english_acronym() -> None:
    html = (SITE / "es" / "index.html").read_text(encoding="utf-8")
    assert '<p class="kicker" lang="en"><b>C</b>AD <b>A</b>nd <b>R</b>elative <b>D</b>imensions <b>I</b>n <b>S</b>olids</p>' in html


def test_es_results_marks_english_phrase_and_dynamic_report() -> None:
    html = (SITE / "es" / "results.html").read_text(encoding="utf-8")
    results_js = (SITE / "results.js").read_text(encoding="utf-8")
    assert '<span lang="en">No CNEXTINFOS marker</span>' in html
    assert '<div id="toc" lang="en"></div>' in html
    assert '<div id="doc-body" lang="en"><p class="status" lang="es">' in html
    assert '<script src="../results.js"></script>' in html
    assert '<div class="doc-error" role="alert" lang="es">' in results_js


def test_compact_drop_zone_uses_localized_dom_labels_not_css_content() -> None:
    css = (SITE / "viewer" / "viewer.css").read_text(encoding="utf-8")
    en_html = (SITE / "viewer" / "viewer.html").read_text(encoding="utf-8")
    es_html = (SITE / "es" / "viewer.html").read_text(encoding="utf-8")

    assert ".drop.compact .drop-inner::before" not in css
    assert "Load another .CATPart" not in css
    assert ".drop.compact .drop-compact-label" in css
    assert '<span class="drop-compact-label">Load another .CATPart — click or drop here.</span>' in en_html
    assert '<span class="drop-compact-label">Cargar otro .CATPart — haz clic o suelta aquí.</span>' in es_html


def test_viewer_i18n_translates_attributes_and_dynamic_mutations() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js runtime not found on PATH")

    script = r"""
import assert from "node:assert/strict";
import { getLang, t, formatNumber } from "./site/viewer/i18n.js";

globalThis.document = { documentElement: { lang: "es" } };
assert.equal(getLang(), "es");

assert.equal(t("assembly.vis.aria", { name: "Bracket.1" }), "Alternar visibilidad de Bracket.1");
assert.equal(t("assembly.vis.hide"), "Ocultar instancia");
assert.equal(t("assembly.vis.show"), "Mostrar instancia");
assert.equal(t("assembly.iso.aria", { name: "Bracket.1" }), "Aislar Bracket.1");
assert.equal(t("assembly.iso.isolate"), "Aislar instancia");
assert.equal(t("assembly.iso.restore"), "Mostrar todas las instancias");
assert.equal(t("assembly.selectRootAria"), "Seleccionar producto raíz del ensamble");
assert.equal(t("assembly.inspector.spatialTableAria"), "Tabla de coordenadas espaciales");
assert.equal(t("assembly.inspector.identityTableAria"), "Tabla de coordenadas en el origen");
assert.equal(t("assembly.summary.unresolved"), "Faltantes");
assert.equal(t("assembly.summary.unresolvedTitle"), "Archivos de pieza faltantes entre los archivos cargados");
assert.equal(t("badge.undecodable.label"), "Posición no disponible");
assert.equal(
  t("badge.undecodable.tooltip"),
  "No se pudo leer la posición: se oculta en lugar de colocarla en el origen",
);
assert.equal(t("quality.dupPin", { count: 3 }), "Uniones estimadas · 3 lazos");
assert.equal(
  t("quality.note"),
  "La malla se puede inspeccionar, pero algunas superficies se omitieron o estimaron.",
);
assert.equal(
  formatNumber(1234.5, { minimumFractionDigits: 1, maximumFractionDigits: 1 }),
  new Intl.NumberFormat("es", { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(1234.5),
);

globalThis.document = { documentElement: { lang: "en" } };
assert.equal(getLang(), "en");
assert.equal(t("assembly.vis.aria", { name: "Bracket.1" }), "Toggle visibility for Bracket.1");
assert.equal(t("assembly.iso.restore"), "Restore all instances");
assert.equal(formatNumber(1234.5, { minimumFractionDigits: 1, maximumFractionDigits: 1 }), "1,234.5");

console.log(JSON.stringify({ ok: true }));
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert proc.returncode == 0, f"Node i18n test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    assert json.loads(proc.stdout)["ok"] is True
