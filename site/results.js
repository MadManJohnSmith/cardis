/* Shared loader for the full technical results pages (site/results.html and
   site/es/results.html): fetches docs/results.md, renders markdown with
   locale-aware route prefixes, builds the h2 table of contents, announces
   concise status updates, and moves focus to hash or TOC targets. */
(function () {
  "use strict";
  const es = window.MD.isSpanish();
  const src = document.currentScript && document.currentScript.getAttribute("src");
  const prefix = src ? src.replace(/results\.js(?:\?.*)?$/, "") : (es ? "../" : "");
  const body = document.getElementById("doc-body");
  const toc = document.getElementById("toc");
  const docStatus = document.getElementById("doc-status");
  if (!body || !toc) return;

  const route = prefix
    ? (p, h) => {
        const r = window.MD.siteRoute(p, h);
        return r && !/^(https?:|#|results\.html)/.test(r) ? prefix + r : r;
      }
    : window.MD.siteRoute;

  window.MD.bindAnchorFocus(toc, { updateHash: true });
  window.MD.bindAnchorFocus(body, { updateHash: true });
  window.addEventListener("hashchange", () => {
    if (location.hash.length > 1) {
      window.MD.focusTarget(location.hash.slice(1), { scroll: true });
    }
  });

  window.MD.announceStatus(docStatus, window.MD.statusText("loadingResults"));
  fetch(prefix + "docs/results.md", { cache: "no-cache" })
    .then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.text(); })
    .then((text) => {
      body.innerHTML = window.MD.renderMarkdown(text, { path: "docs/results.md", route });
      const h1 = body.querySelector("h1");
      if (h1) h1.remove();
      toc.innerHTML = Array.from(body.querySelectorAll("h2")).map((h) =>
        '<a href="#' + h.id + '">' + h.textContent.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c])) + "</a>").join("");
      window.MD.announceStatus(docStatus, window.MD.statusText("loadedResults"));
      if (location.hash.length > 1) {
        window.MD.focusTarget(location.hash.slice(1), { scroll: true });
      }
    })
    .catch((e) => {
      window.MD.announceStatus(docStatus, "");
      body.innerHTML = es
        ? '<p class="status err" role="alert">No se pudieron cargar los resultados completos (' + e.message +
          '). Léelos en <a href="https://github.com/MadManJohnSmith/cardis/blob/main/docs/results.md">GitHub</a>.</p>'
        : '<p class="status err" role="alert">Could not load the full results (' + e.message +
          '). Read them on <a href="https://github.com/MadManJohnSmith/cardis/blob/main/docs/results.md">GitHub</a>.</p>';
    });
})();
