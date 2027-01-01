#!/usr/bin/env python3
"""Write the shared chrome of every site page: head metadata, top bar and footer.

The site is plain HTML with no build step, so the parts every page repeats live
here once and are written into each page between marker comments:

- ``<!-- chrome:head -->`` … ``<!-- /chrome:head -->``: fonts, canonical address,
  language alternates and the title, description and image used when a link to
  the page is shared;
- ``<!-- chrome:nav -->`` … ``<!-- /chrome:nav -->``: skip link and top bar;
- ``<!-- chrome:footer -->`` … ``<!-- /chrome:footer -->``: site map and legal note.

Menu and footer are therefore plain HTML and work without JavaScript. It also
writes ``sitemap.xml`` and ``robots.txt``. Running it again rewrites the same
bytes, so it is safe to run after any edit:

    python3 scripts/site_chrome.py          # rewrite site/
    python3 scripts/site_chrome.py --check  # exit 1 if a page is out of date

The Spanish pages are translated by hand. Each one records, in a
``<meta name="cardis:translation-of">`` tag, a digest of the English page it
was translated from (chrome and live figures left out, so neither a menu
change nor a new measurement counts). When the English text changes, the
check fails until the Spanish page is updated and stamped again:

    python3 scripts/site_chrome.py --stamp-translations
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
BASE = "https://madmanjohnsmith.github.io/cardis/"
REPO = "https://github.com/MadManJohnSmith/cardis"
SHARE_IMAGE = BASE + "img/cardis-share.png"
FONTS = (
    "https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700"
    "&family=Unbounded:wght@700;800&display=swap"
)

# path -> (lang, nav key, share title, share description)
PAGES: dict[str, tuple[str, str, str, str]] = {
    "index.html": ("en", "index", "CARDIS: open CATIA V5 files without CATIA",
                   "CARDIS reads CATIA V5 .CATPart and .CATProduct files without CATIA. View parts and assemblies in 3D in your browser, check their details, or export meshes. Free and open source."),
    "results.html": ("en", "results", "Results — CARDIS",
                     "What CARDIS can do today, in plain words: how many CATIA files it reads, how many parts it shows in 3D, and what each figure means."),
    "docs.html": ("en", "docs", "Docs — CARDIS",
                  "User guide for the 3D viewer and CLI, supported formats, troubleshooting, how CARDIS is built, the CATIA V5 file format, roadmap and release notes."),
    "gallery.html": ("en", "gallery", "Export gallery — CARDIS",
                     "Real 3D meshes written by CARDIS's export tool, from generated test files and a real public CATIA part."),
    "evidence.html": ("en", "evidence", "Evidence — CARDIS",
                      "The data behind CARDIS's claims about the CATIA V5 format, searchable and sortable."),
    "grind.html": ("en", "grind", "Progress log — CARDIS",
                   "How CARDIS got here: dated milestones, the measurement chart and the full working log."),
    "exact-step.html": ("en", "exact-step", "Exact STEP progress — CARDIS",
                        "The research track toward exact CAD solids from CATIA V5 files, with its latest measurements."),
    "viewer/viewer.html": ("en", "viewer", "3D viewer — CARDIS",
                           "Open CATIA V5 .CATPart and .CATProduct files in 3D in your browser. Nothing is uploaded."),
    "licensing.html": ("en", "licensing", "Licensing — CARDIS",
                       "Commercial licensing for CARDIS without AGPL obligations: AGPL-3.0 vs. Commercial comparison, optional support and SLAs, FAQ, and inquiry form."),
    "404.html": ("en", "", "Page not found — CARDIS",
                 "This page does not exist. CARDIS used to be called catpart-parser."),
    "es/index.html": ("es", "index", "CARDIS: abre archivos CATIA V5 sin CATIA",
                      "CARDIS lee archivos CATIA V5 .CATPart y .CATProduct sin CATIA. Ve piezas y ensambles en 3D en tu navegador, revisa sus detalles o exporta mallas. Libre y de código abierto."),
    "es/viewer.html": ("es", "viewer", "Visor 3D — CARDIS",
                       "Abre archivos CATIA V5 .CATPart y .CATProduct en 3D en tu navegador. No se sube nada."),
    "es/results.html": ("es", "results", "Resultados — CARDIS",
                        "Lo que CARDIS puede hacer hoy, en palabras claras: cuántos archivos CATIA lee, cuántas piezas muestra en 3D y qué significa cada cifra."),
    "es/licensing.html": ("es", "licensing", "Licencia — CARDIS",
                          "Licencia comercial de CARDIS sin obligaciones AGPL: comparación AGPL-3.0 vs. Comercial, soporte y SLA opcionales, preguntas frecuentes y formulario de solicitud."),
}
VIEWERS = ("viewer/viewer.html", "es/viewer.html")
# Pages that exist in both languages: English path -> Spanish path.
TRANSLATED = {"index.html": "es/index.html", "results.html": "es/results.html",
              "viewer/viewer.html": "es/viewer.html", "licensing.html": "es/licensing.html"}

NAV = {
    "en": [("viewer", "Viewer", "viewer/viewer.html"),
           ("docs", "Docs", "docs.html"), ("gallery", "Gallery", "gallery.html")],
    "es": [("viewer", "Visor", "es/viewer.html"),
           ("docs", "Docs", "docs.html"), ("gallery", "Galería", "gallery.html")],
}
RESEARCH_NAV = {
    "en": [("results", "Results", "results.html"), ("exact-step", "Exact STEP", "exact-step.html"),
           ("evidence", "Evidence", "evidence.html"), ("grind", "Progress", "grind.html")],
    "es": [("results", "Resultados", "es/results.html"), ("exact-step", "STEP exacto", "exact-step.html"),
           ("evidence", "Evidencia", "evidence.html"), ("grind", "Progreso", "grind.html")],
}
TEXT = {
    "en": {"skip": "Skip to content", "site": "Site", "other": "Español", "theme": "Switch between light and dark",
           "research": "Research", "menu": "Menu",
           "cols": [
               ("Use it", [("Open the viewer", "viewer/viewer.html"),
                           ("Submarine demo", "viewer/viewer.html?flatAssembly=assets/s42/assembly.json"),
                           ("Install the tools", REPO + "#try-it"), ("Export gallery", "gallery.html")]),
               ("Results", [("All results", "results.html"), ("Exact STEP progress", "exact-step.html"),
                            ("Progress log", "grind.html"), ("Evidence", "evidence.html")]),
               ("Docs", [("User guide", "docs.html#viewer-manual"), ("Supported formats", "docs.html#supported-formats"),
                         ("Troubleshooting", "docs.html#troubleshooting"), ("How it's built", "docs.html#architecture"),
                         ("File format", "docs.html#format/README"), ("Roadmap", "docs.html#roadmap"),
                         ("Release notes", "docs.html#release-1.0")]),
               ("Project", [("Source on GitHub", REPO), ("Report a problem", REPO + "/issues/new"),
                            ("License (AGPL-3.0)", REPO + "/blob/main/LICENSE"),
                            ("Commercial license", "licensing.html")]),
           ],
           "legal": "This project reads the format for interoperability. It uses no Dassault code and no leaked "
                    "specifications. CATIA is a trademark of Dassault Systèmes SE; this project is not affiliated with or "
                    "endorsed by Dassault Systèmes. CARDIS was first published as catpart-parser. © 2026 Alan Daniel Salas Parada. Licensed under AGPL-3.0-only or a commercial license."},
    "es": {"skip": "Ir al contenido", "site": "Sitio", "other": "English", "theme": "Cambiar entre claro y oscuro",
           "research": "Investigación", "menu": "Menú",
           "cols": [
               ("Úsalo", [("Abrir el visor", "es/viewer.html"),
                          ("Demo del submarino", "es/viewer.html?flatAssembly=../viewer/assets/s42/assembly.json"),
                          ("Instalar las herramientas", REPO + "#try-it"), ("Galería", "gallery.html")]),
               ("Resultados", [("Todos los resultados", "es/results.html"), ("Avance de STEP exacto", "exact-step.html"),
                               ("Registro de progreso", "grind.html"), ("Evidencia", "evidence.html")]),
               ("Docs", [("Guía de uso", "docs.html#viewer-manual"), ("Formatos compatibles", "docs.html#supported-formats"),
                         ("Solución de problemas", "docs.html#troubleshooting"), ("Cómo está hecho", "docs.html#architecture"),
                         ("Formato de archivo", "docs.html#format/README"), ("Hoja de ruta", "docs.html#roadmap"),
                         ("Notas de versión", "docs.html#release-1.0")]),
               ("Proyecto", [("Código en GitHub", REPO), ("Reportar un problema", REPO + "/issues/new"),
                             ("Licencia (AGPL-3.0)", REPO + "/blob/main/LICENSE"),
                             ("Licencia comercial", "es/licensing.html")]),
           ],
           "legal": "Este proyecto lee el formato para lograr interoperabilidad. No usa código de Dassault ni especificaciones "
                    "filtradas. CATIA es una marca de Dassault Systèmes SE; este proyecto no está afiliado a Dassault Systèmes "
                    "ni cuenta con su respaldo. CARDIS se publicó primero como catpart-parser. © 2026 Alan Daniel Salas Parada. Licencia AGPL-3.0-only o licencia comercial."},
}
LOGO = (
    '<svg viewBox="0 0 64 64" fill="none" aria-hidden="true">'
    '<circle cx="32" cy="32" r="28" stroke="#ff5a36" stroke-width="4.5"/>'
    '<circle cx="32" cy="32" r="20.5" stroke="var(--cool)" stroke-width="1.6" stroke-dasharray="2.4 3.2"/>'
    '<path d="M32 15.5 46.3 23.75 32 32 17.7 23.75Z" fill="#ff5a36"/>'
    '<path d="M17.7 23.75 32 32v16.5l-14.3-8.25Z" fill="currentColor"/>'
    '<path d="M32 32 46.3 23.75v16.5L32 48.5Z" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>'
    '<path d="M32 40.25 46.3 32M39.15 27.9v16.5M32 32l7.15 4.12M39.15 27.9 46.3 32M32 40.25l7.15 4.13'
    'M39.15 36.02l7.15 4.13" stroke="currentColor" stroke-width="1.2"/></svg>'
)


# Half-filled circle: one button that switches between light and dark.
THEME_ICON = (
    '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="8.5" '
    'stroke="currentColor" stroke-width="1.8"/><path d="M12 3.5a8.5 8.5 0 0 1 0 17Z" fill="currentColor"/></svg>'
)
MENU_ICON = (
    '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true">'
    '<path d="M4 7h16M4 12h16M4 17h16" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>'
)
CHEVRON_ICON = (
    '<svg class="chev" viewBox="0 0 16 16" fill="none" aria-hidden="true">'
    '<path d="M4.5 6.5 8 10l3.5-3.5" stroke="currentColor" stroke-width="1.6" '
    'stroke-linecap="round" stroke-linejoin="round"/></svg>'
)


def _up(path: str) -> str:
    return "../" * path.count("/")


def _href(path: str, target: str) -> str:
    return target if target.startswith("http") else _up(path) + target


def _is_en_only_target(target: str) -> bool:
    if target.startswith("http"):
        return False
    base = target.split("#", 1)[0].split("?", 1)[0]
    return base in PAGES and PAGES[base][0] == "en" and base not in TRANSLATED


EN_BADGE = ' <span class="en-badge" aria-label="en inglés">EN</span>'


def _pair(path: str) -> tuple[str, str]:
    """(language switch target, its language) for a page."""
    if path in TRANSLATED:
        return TRANSLATED[path], "es"
    for en, es in TRANSLATED.items():
        if es == path:
            return en, "en"
    return ("es/index.html", "es") if PAGES[path][0] == "en" else ("index.html", "en")


def head_block(path: str) -> str:
    lang, _, title, desc = PAGES[path]
    url = BASE + (path[:-len("index.html")] if path.endswith("index.html") else path)
    e = html.escape
    lines = [
        # The reader's theme choice, applied before the page paints.
        '<script>try{var t=localStorage.getItem("cardis-theme");'
        'if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t)}catch(e){}</script>',
        # The viewer makes no request to another server, so it uses system fonts.
        *([] if path in VIEWERS else [
            '<link rel="preconnect" href="https://fonts.googleapis.com">',
            '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>',
            f'<link rel="stylesheet" href="{e(FONTS)}">',
        ]),
        f'<link rel="canonical" href="{url}">',
        '<meta property="og:type" content="website">',
        '<meta property="og:site_name" content="CARDIS">',
        f'<meta property="og:title" content="{e(title)}">',
        f'<meta property="og:description" content="{e(desc)}">',
        f'<meta property="og:url" content="{url}">',
        f'<meta property="og:image" content="{SHARE_IMAGE}">',
        '<meta property="og:image:width" content="1200">',
        '<meta property="og:image:height" content="630">',
        '<meta property="og:image:alt" content="' + ("El logo de CARDIS: un aro alrededor de un sólido con una cara mallada."
                                                     if lang == "es" else "The CARDIS logo, a ring around a solid with a meshed face.") + '">',
        f'<meta property="og:locale" content="{"es_MX" if lang == "es" else "en_US"}">',
        '<meta name="twitter:card" content="summary_large_image">',
    ]
    en = path if path in TRANSLATED else next((k for k, v in TRANSLATED.items() if v == path), None)
    if en:
        lines.append(f'<link rel="alternate" hreflang="en" href="{BASE + (en[:-10] if en.endswith("index.html") else en)}">')
        es = TRANSLATED[en]
        lines.append(f'<link rel="alternate" hreflang="es" href="{BASE + (es[:-10] if es.endswith("index.html") else es)}">')
    if path.endswith("index.html") and path != "viewer/index.html":
        lines.append(software_ld(lang, url, desc))
    return "\n".join(lines)


def software_ld(lang: str, url: str, desc: str) -> str:
    """Structured data that tells search engines what CARDIS is (schema.org).
    Only facts the repository states: name, license, language, repository."""
    data = {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": "CARDIS",
        "alternateName": ["CAD And Relative Dimensions In Solids", "catpart-parser"],
        "description": desc,
        "url": url,
        "inLanguage": lang,
        "applicationCategory": "DeveloperApplication",
        "operatingSystem": (
            "Cualquier sistema con Python 3.11 o posterior; el visor funciona en un navegador web"
            if lang == "es"
            else "Any system with Python 3.11 or later; the viewer runs in a web browser"
        ),
        "license": "https://www.gnu.org/licenses/agpl-3.0.html",
        "sameAs": "https://github.com/MadManJohnSmith/cardis",
        "image": SHARE_IMAGE,
        "author": {"@type": "Person", "name": "Alan Daniel Salas Parada"},
    }
    body = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json">{body}</script>'



def nav_block(path: str) -> str:
    lang, key, _, _ = PAGES[path]
    t = TEXT[lang]
    primary = []
    for k, label, target in NAV[lang]:
        cur = ' class="active" aria-current="page"' if k == key else ""
        en_only = lang == "es" and _is_en_only_target(target)
        hreflang = ' hreflang="en"' if en_only else ""
        badge = EN_BADGE if en_only else ""
        primary.append(f'<a{cur}{hreflang} href="{_href(path, target)}">{label}{badge}</a>')
    research_keys = {k for k, _, _ in RESEARCH_NAV[lang]}
    research_links = []
    for k, label, target in RESEARCH_NAV[lang]:
        cur = ' class="active" aria-current="page"' if k == key else ""
        en_only = lang == "es" and _is_en_only_target(target)
        hreflang = ' hreflang="en"' if en_only else ""
        badge = EN_BADGE if en_only else ""
        research_links.append(f'<a{cur}{hreflang} href="{_href(path, target)}">{label}{badge}</a>')
    res_cur = ' class="active"' if key in research_keys else ""
    research_menu = (
        f'<details class="nav-menu">'
        f'<summary{res_cur}>{t["research"]}{CHEVRON_ICON}</summary>'
        f'<div class="nav-pop">{"".join(research_links)}</div>'
        f'</details>'
    )
    gh_link = f'<a class="gh" href="{REPO}">GitHub</a>'
    other, other_lang = _pair(path)
    lang_link = f'<a class="lang" hreflang="{other_lang}" lang="{other_lang}" href="{_href(path, other)}">{t["other"]}</a>'
    home = _href(path, "es/index.html" if lang == "es" else "index.html")
    desktop_links = "".join(primary) + research_menu + gh_link + lang_link
    drawer = (
        f'<details class="nav-drawer">'
        f'<summary class="nav-toggle">{MENU_ICON}<span>{t["menu"]}</span></summary>'
        f'<div class="drawer-panel">'
        f'<div class="drawer-primary">{"".join(primary)}</div>'
        f'<div class="drawer-group"><p class="drawer-label">{t["research"]}</p>{"".join(research_links)}</div>'
        f'<div class="drawer-util">{gh_link}{lang_link}</div>'
        f'</div></details>'
    )
    return (
        f'<a class="skip" href="#main">{t["skip"]}</a>\n'
        f'<nav class="top" aria-label="{t["site"]}"><div class="in">'
        f'<a class="logo" href="{home}">{LOGO}CARDIS</a>'
        f'<div class="links">{desktop_links}</div>'
        f'<div class="nav-actions">'
        f'<button class="theme" type="button" hidden aria-label="{t["theme"]}" title="{t["theme"]}">{THEME_ICON}</button>'
        f'{drawer}</div>'
        '</div></nav>'
    )


def footer_block(path: str) -> str:
    lang = PAGES[path][0]
    t = TEXT[lang]

    def _item(label: str, target: str) -> str:
        en_only = lang == "es" and _is_en_only_target(target)
        hreflang = ' hreflang="en"' if en_only else ""
        badge = EN_BADGE if en_only else ""
        return f'<li><a{hreflang} href="{html.escape(_href(path, target))}">{label}{badge}</a></li>'

    cols = "".join(
        f'<div><p class="foot-head">{title}</p><ul>'
        + "".join(_item(label, target) for label, target in items)
        + "</ul></div>"
        for title, items in t["cols"]
    )
    return f'<footer><div class="cols">{cols}</div><p class="legal">{t["legal"]}</p></footer>'


def _put(text: str, name: str, block: str, anchor: re.Pattern, where: str) -> str:
    start, end = f"<!-- chrome:{name} -->", f"<!-- /chrome:{name} -->"
    wrapped = f"{start}\n{block}\n{end}"
    if start in text:
        return re.sub(re.escape(start) + r".*?" + re.escape(end), lambda _: wrapped, text, count=1, flags=re.S)
    m = anchor.search(text)
    if not m:
        raise SystemExit(f"{name}: no place to put the block")
    i = m.start() if where == "before" else m.end()
    return text[:i] + wrapped + "\n" + text[i:]


def render(path: str, text: str) -> str:
    # Old JavaScript-built placeholders give way to the static chrome.
    text = re.sub(r'\n?\s*<nav data-page="[^"]*"></nav>\n?', "\n", text)
    text = re.sub(r'<footer data-common></footer>', "<!-- chrome:footer -->\n<!-- /chrome:footer -->", text)
    text = re.sub(r'<html lang="[a-z]+">', f'<html lang="{PAGES[path][0]}">', text, count=1)
    # The 404 page is served at any depth; its <base> is the site's own path.
    site_path = "/" + BASE.split("://", 1)[1].split("/", 1)[1]
    text = re.sub(r'<base href="[^"]*">', f'<base href="{site_path}">', text, count=1)
    # Title and description come from PAGES, so the shared and the shown text agree.
    _, _, title, desc = PAGES[path]
    text = re.sub(r"<title>.*?</title>", lambda _: f"<title>{html.escape(title, quote=False)}</title>", text, count=1)
    text = re.sub(r'<meta name="description" content="[^"]*">',
                  lambda _: f'<meta name="description" content="{html.escape(desc)}">', text, count=1)
    text = re.sub(
        r'<div class="page"><div class="wrap"(?: id="main")?>',
        '<div class="page"><main class="wrap" id="main" tabindex="-1">',
        text,
        count=1,
    )
    text = _put(text, "head", head_block(path), re.compile(r'<link rel="stylesheet" href="[./]*style\.css">'), "before")
    text = _put(text, "nav", nav_block(path), re.compile(r"<body>"), "after")
    text = _put(text, "footer", footer_block(path), re.compile(r"</div>\s*<script"), "before")
    return text


_CHROME = re.compile(r"<!-- chrome:(\w+) -->.*?<!-- /chrome:\1 -->", re.S)
_FIGURE = re.compile(r'(<span data-fig="[^"]+">)[^<]*(</span>)')
_STAMP = re.compile(r'<meta name="cardis:translation-of" content="([^"]*)">\n?')


def source_digest(text: str) -> str:
    """What a translation follows: the English page without its chrome, live
    figure values or language attribute."""
    text = _CHROME.sub("", text)
    text = _FIGURE.sub(r"\1\2", text)
    text = re.sub(r'<html lang="[a-z]+">', "<html>", text, count=1)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def stamp(en: str, es_text: str) -> str:
    """The Spanish page with its translation-of tag set to the current English page."""
    tag = f'<meta name="cardis:translation-of" content="{en} {source_digest((SITE / en).read_text(encoding="utf-8"))}">\n'
    if _STAMP.search(es_text):
        return _STAMP.sub(lambda _: tag, es_text, count=1)
    return es_text.replace("</title>\n", "</title>\n" + tag, 1)


def stale_translations() -> list[str]:
    out = []
    for en, es in TRANSLATED.items():
        m = _STAMP.search((SITE / es).read_text(encoding="utf-8"))
        want = f"{en} {source_digest((SITE / en).read_text(encoding='utf-8'))}"
        if not m or m.group(1) != want:
            out.append(es)
    return out


#: Pages that exist but are not destinations (served for missing addresses).
NOT_IN_SITEMAP = {"404.html"}


def sitemap() -> str:
    urls = "".join(
        f"  <url><loc>{BASE + (p[:-10] if p.endswith('index.html') else p)}</loc></url>\n"
        for p in PAGES if p not in NOT_IN_SITEMAP
    )
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n'


def robots() -> str:
    return f"User-agent: *\nAllow: /\nSitemap: {BASE}sitemap.xml\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="report pages that are out of date and change nothing")
    ap.add_argument("--stamp-translations", action="store_true",
                    help="record that each Spanish page now matches its English page")
    args = ap.parse_args(argv)
    if args.stamp_translations:
        for en, es in TRANSLATED.items():
            f = SITE / es
            f.write_text(stamp(en, f.read_text(encoding="utf-8")), encoding="utf-8")
        print("stamped " + ", ".join(TRANSLATED.values()))
        return 0
    stale = []
    outputs = {p: None for p in PAGES}
    for path in PAGES:
        f = SITE / path
        old = f.read_text(encoding="utf-8")
        outputs[path] = (f, old, render(path, old))
    extra = {SITE / "sitemap.xml": sitemap(), SITE / "robots.txt": robots()}
    for f, old, new in outputs.values():
        if new != old:
            stale.append(f)
            if not args.check:
                f.write_text(new, encoding="utf-8")
    for f, new in extra.items():
        if not f.exists() or f.read_text(encoding="utf-8") != new:
            stale.append(f)
            if not args.check:
                f.write_text(new, encoding="utf-8")
    if args.check and stale:
        print("out of date: " + ", ".join(str(s.relative_to(SITE)) for s in stale))
        return 1
    behind = stale_translations()
    if behind:
        print("translation behind its English page: " + ", ".join(behind)
              + " (update the Spanish text, then run --stamp-translations)")
        return 1
    print(("up to date" if not stale else "wrote " + ", ".join(str(s.relative_to(SITE)) for s in stale)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
