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
  const drawer = document.getElementById("toc-drawer");
  const tocCurrent = document.getElementById("toc-current");
  const docStatus = document.getElementById("doc-status");
  if (!body || !toc) return;

  const desktopMQ = typeof window.matchMedia === "function" ? window.matchMedia("(min-width: 980px)") : null;
  function syncDrawerForViewport() {
    if (drawer && desktopMQ) drawer.open = desktopMQ.matches;
  }
  function closeMobileDrawer() {
    if (drawer && desktopMQ && !desktopMQ.matches) drawer.open = false;
  }
  syncDrawerForViewport();
  if (desktopMQ) {
    if (typeof desktopMQ.addEventListener === "function") {
      desktopMQ.addEventListener("change", syncDrawerForViewport);
    } else if (typeof desktopMQ.addListener === "function") {
      desktopMQ.addListener(syncDrawerForViewport);
    }
  }

  const route = prefix
    ? (p, h) => {
        const r = window.MD.siteRoute(p, h);
        return r && !/^(https?:|#|results\.html)/.test(r) ? prefix + r : r;
      }
    : window.MD.siteRoute;

  const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  function decodeHash(raw) {
    const id = String(raw || "").replace(/^#/, "");
    if (!id) return "";
    try {
      return decodeURIComponent(id);
    } catch (e) {
      return id;
    }
  }
  function setActiveSection(id) {
    const links = Array.from(toc.querySelectorAll("a[data-id]"));
    if (!links.length) return;
    const match = id ? links.find((a) => a.getAttribute("data-id") === id) : null;
    const activeLink = match || links[0];
    const activeId = activeLink.getAttribute("data-id");
    if (typeof window.MD.setActiveLink === "function") {
      window.MD.setActiveLink(toc, activeId, { current: "location" });
    } else {
      links.forEach((a) => {
        const isActive = a === activeLink;
        a.classList.toggle("active", isActive);
        if (isActive) a.setAttribute("aria-current", "location");
        else a.removeAttribute("aria-current");
      });
    }
    if (tocCurrent) tocCurrent.textContent = activeLink.textContent;
  }

  let sectionObserver = null;
  function observeSections(headings) {
    if (sectionObserver) {
      sectionObserver.disconnect();
      sectionObserver = null;
    }
    if (!headings.length || typeof IntersectionObserver !== "function") return;
    const visible = new Set();
    sectionObserver = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) visible.add(entry.target);
          else visible.delete(entry.target);
        });
        if (visible.size > 0) {
          const first = headings.find((h) => visible.has(h));
          if (first) setActiveSection(first.id);
        }
      },
      { rootMargin: "-80px 0px -70% 0px", threshold: 0 }
    );
    headings.forEach((h) => sectionObserver.observe(h));
  }

  let activeController = null;
  let requestSeq = 0;

  function announce(msg, opts) {
    if (opts && opts.assertive) {
      window.MD.announceStatus(docStatus, "");
      if (window.CARDIS && typeof window.CARDIS.announceStatus === "function") {
        window.CARDIS.announceStatus(msg, opts);
      }
      return;
    }
    if (docStatus) {
      window.MD.announceStatus(docStatus, msg);
    } else if (window.CARDIS && typeof window.CARDIS.announceStatus === "function") {
      window.CARDIS.announceStatus(msg, opts);
    }
  }

  toc.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-id]");
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
    setActiveSection(a.getAttribute("data-id"));
    closeMobileDrawer();
  });
  window.MD.bindAnchorFocus(toc, { updateHash: true });
  window.MD.bindAnchorFocus(body, { updateHash: true });
  window.addEventListener("hashchange", () => {
    if (location.hash.length > 1) {
      const id = decodeHash(location.hash);
      setActiveSection(id);
      closeMobileDrawer();
      window.MD.focusTarget(location.hash.slice(1), { scroll: true });
    }
  });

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
    announce(window.MD.statusText("loadingResults"));
    const opts = controller ? { cache: "no-cache", signal: controller.signal } : { cache: "no-cache" };
    fetch(prefix + "docs/results.md", opts)
      .then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.text(); })
      .then((text) => {
        if (seq !== requestSeq) return;
        activeController = null;
        body.innerHTML = window.MD.renderMarkdown(text, { path: "docs/results.md", route });
        const h1 = body.querySelector("h1");
        if (h1) h1.remove();
        const headings = Array.from(body.querySelectorAll("h2[id]"));
        toc.innerHTML = headings.map((h) =>
          '<a href="#' + esc(h.id) + '" data-id="' + esc(h.id) + '">' + esc(h.textContent) + "</a>").join("");
        const initialId = location.hash.length > 1 ? decodeHash(location.hash) : "";
        setActiveSection(initialId);
        observeSections(headings);
        const loadedMsg = window.MD.statusText("loadedResults") ||
          (es ? "Resultados técnicos completos cargados." : "Full technical results loaded.");
        announce(loadedMsg);
        if (location.hash.length > 1) {
          window.MD.focusTarget(location.hash.slice(1), { scroll: true });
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
        announce(
          es
            ? "No se pudieron cargar los resultados completos (" + msg + ")."
            : "Could not load the full results (" + msg + ").",
          { assertive: true }
        );
      });
  }

  body.addEventListener("click", (e) => {
    if (e.target.closest('button[data-retry="results"]')) loadResults();
  });

  loadResults();
})();
