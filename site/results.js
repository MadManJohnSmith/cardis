/* Shared loader for the full technical results pages (site/results.html and
   site/es/results.html): fetches docs/results.md, renders markdown with
   locale-aware route prefixes, builds the h2 table of contents, and scrolls to
   any hash target. */
(function () {
  "use strict";
  const es = document.documentElement.lang === "es";
  const src = document.currentScript && document.currentScript.getAttribute("src");
  const prefix = src ? src.replace(/results\.js(?:\?.*)?$/, "") : (es ? "../" : "");
  const body = document.getElementById("doc-body");
  const toc = document.getElementById("toc");
  if (!body || !toc) return;

  const route = prefix
    ? (p, h) => {
        const r = window.MD.siteRoute(p, h);
        return r && !/^(https?:|#|results\.html)/.test(r) ? prefix + r : r;
      }
    : window.MD.siteRoute;

  const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let activeController = null;
  let requestSeq = 0;

  function loadResults() {
    const seq = ++requestSeq;
    if (activeController) {
      activeController.abort();
      activeController = null;
    }
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    activeController = controller;
    body.innerHTML = es
      ? '<p class="status" lang="es">Cargando los resultados completos…</p>'
      : '<p class="status">Loading the full results…</p>';
    const opts = controller ? { cache: "no-cache", signal: controller.signal } : { cache: "no-cache" };
    fetch(prefix + "docs/results.md", opts)
      .then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.text(); })
      .then((text) => {
        if (seq !== requestSeq) return;
        activeController = null;
        body.innerHTML = window.MD.renderMarkdown(text, { path: "docs/results.md", route });
        const h1 = body.querySelector("h1");
        if (h1) h1.remove();
        toc.innerHTML = Array.from(body.querySelectorAll("h2")).map((h) =>
          '<a href="#' + h.id + '">' + h.textContent.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c])) + "</a>").join("");
        if (location.hash) { const t = document.getElementById(location.hash.slice(1)); if (t) t.scrollIntoView(); }
        if (window.CARDIS && typeof window.CARDIS.announceStatus === "function") {
          window.CARDIS.announceStatus(es ? "Resultados técnicos completos cargados." : "Full technical results loaded.");
        }
      })
      .catch((e) => {
        if ((e && e.name === "AbortError") || seq !== requestSeq) return;
        activeController = null;
        const msg = e && e.message ? e.message : "network error";
        body.innerHTML = es
          ? '<div class="doc-error" role="alert" lang="es">' +
            '<span class="doc-error-msg">No se pudieron cargar los resultados completos (' + esc(msg) + ").</span>" +
            '<button type="button" class="retry-btn" data-retry="results">Reintentar</button>' +
            '<a href="https://github.com/MadManJohnSmith/cardis/blob/main/docs/results.md">Léelos en GitHub.</a>' +
            "</div>"
          : '<div class="doc-error" role="alert">' +
            '<span class="doc-error-msg">Could not load the full results (' + esc(msg) + ").</span>" +
            '<button type="button" class="retry-btn" data-retry="results">Retry</button>' +
            '<a href="https://github.com/MadManJohnSmith/cardis/blob/main/docs/results.md">Read them on GitHub.</a>' +
            "</div>";
        if (window.CARDIS && typeof window.CARDIS.announceStatus === "function") {
          window.CARDIS.announceStatus(
            es
              ? "No se pudieron cargar los resultados completos (" + msg + ")."
              : "Could not load the full results (" + msg + ").",
            { assertive: true }
          );
        }
      });
  }

  body.addEventListener("click", (e) => {
    if (e.target.closest('button[data-retry="results"]')) loadResults();
  });

  loadResults();
})();
