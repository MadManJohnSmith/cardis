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

  fetch(prefix + "docs/results.md", { cache: "no-cache" })
    .then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.text(); })
    .then((text) => {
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
      body.innerHTML = es
        ? '<p class="status err">No se pudieron cargar los resultados completos (' + e.message +
          '). Léelos en <a href="https://github.com/MadManJohnSmith/cardis/blob/main/docs/results.md">GitHub</a>.</p>'
        : '<p class="status err">Could not load the full results (' + e.message +
          '). Read them on <a href="https://github.com/MadManJohnSmith/cardis/blob/main/docs/results.md">GitHub</a>.</p>';
      if (window.CARDIS && typeof window.CARDIS.announceStatus === "function") {
        window.CARDIS.announceStatus(
          es
            ? "No se pudieron cargar los resultados completos (" + e.message + ")."
            : "Could not load the full results (" + e.message + ").",
          { assertive: true }
        );
      }
    });
})();
