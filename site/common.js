/* Shared behaviour for the CARDIS Pages site. The top bar and footer are plain
   HTML written into every page by scripts/site_chrome.py, so they work without
   JavaScript; this file only adds the Copy buttons on code blocks:
   <div class="codebox"><button class="copy">…</button><pre>…</pre></div> */
(function () {
  var es = document.documentElement.lang === "es";
  var words = es ? { copy: "Copiar", done: "Copiado", fail: "No se pudo copiar" }
                 : { copy: "Copy", done: "Copied", fail: "Copy failed" };

  // Persistent visually-hidden live regions (WCAG 2.2 SC 4.1.3 / ARIA22 & ARIA19).
  // Mounted once on load and never toggled with hidden/display:none so assistive
  // technologies reliably announce updates.
  var regions = { polite: null, assertive: null };
  var pendingFrames = { polite: 0, assertive: 0 };

  function ensureLiveRegion(kind) {
    if (regions[kind] && regions[kind].parentNode) return regions[kind];
    var id = kind === "assertive" ? "cardis-alert-live" : "cardis-status-live";
    var el = document.getElementById(id);
    if (!el) {
      el = document.createElement("div");
      el.id = id;
      el.className = "sr";
      if (kind === "assertive") {
        el.setAttribute("role", "alert");
        el.setAttribute("aria-live", "assertive");
      } else {
        el.setAttribute("role", "status");
        el.setAttribute("aria-live", "polite");
      }
      el.setAttribute("aria-atomic", "true");
      if (document.body) document.body.appendChild(el);
    }
    regions[kind] = el;
    return el;
  }

  function mountLiveRegions() {
    if (!document.body) return;
    ensureLiveRegion("polite");
    ensureLiveRegion("assertive");
  }

  if (document.body) {
    mountLiveRegions();
  } else {
    document.addEventListener("DOMContentLoaded", mountLiveRegions, { once: true });
  }

  function scheduleWrite(fn) {
    if (typeof requestAnimationFrame === "function") return { raf: true, id: requestAnimationFrame(fn) };
    return { raf: false, id: setTimeout(fn, 0) };
  }

  function cancelWrite(handle) {
    if (!handle) return;
    if (handle.raf && typeof cancelAnimationFrame === "function") cancelAnimationFrame(handle.id);
    else clearTimeout(handle.id);
  }

  function announceStatus(message, options) {
    var opts = options || {};
    var assertive = !!(opts.assertive || opts.politeness === "assertive" || opts.role === "alert");
    var kind = assertive ? "assertive" : "polite";
    var el = ensureLiveRegion(kind);
    if (!el) return;
    if (pendingFrames[kind]) {
      cancelWrite(pendingFrames[kind]);
      pendingFrames[kind] = 0;
    }
    el.textContent = "";
    var text = message == null ? "" : String(message).trim();
    if (!text) return;
    pendingFrames[kind] = scheduleWrite(function () {
      pendingFrames[kind] = 0;
      el.textContent = text;
    });
  }

  window.CARDIS = window.CARDIS || {};
  window.CARDIS.announceStatus = announceStatus;

  document.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest(".copy") : null;
    if (!b) return;
    var pre = b.parentNode.querySelector("pre");
    var text = Array.prototype.map.call(pre.querySelectorAll(".cmd"), function (n) { return n.textContent; }).join("\n") || pre.textContent;
    var done = function (ok) {
      var msg = ok ? words.done : words.fail;
      b.textContent = msg;
      announceStatus(msg);
      if (b._copyTimer) clearTimeout(b._copyTimer);
      b._copyTimer = setTimeout(function () {
        b._copyTimer = 0;
        b.textContent = words.copy;
      }, 1600);
    };
    if (navigator.clipboard) navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(false); });
    else done(false);
  });

  // Remember the last Spanish page visited in this session so English-only
  // pages opened from Spanish can offer a one-click return banner.
  var LAST_ES_KEY = "cardis-last-es-url";
  var ES_RETURN_DISMISSED_KEY = "cardis-es-return-dismissed";
  if (es) {
    try {
      sessionStorage.setItem(LAST_ES_KEY, location.pathname + location.search + location.hash);
      sessionStorage.removeItem(ES_RETURN_DISMISSED_KEY);
    } catch (e) {}
  }

  // Language offer: on an English page that has a Spanish version, a reader
  // whose browser prefers Spanish is offered it once. Nothing switches by itself.
  var alt = document.querySelector('link[rel="alternate"][hreflang="es"]');
  var main = document.getElementById("main");
  var wants = (navigator.languages || [navigator.language || ""]).some(function (l) { return /^es\b/i.test(l); });
  var seen = false;
  try { seen = localStorage.getItem("cardis-lang-offer") === "no"; } catch (e) {}
  if (!es && alt && main && wants && !seen) {
    var here = location.pathname.replace(/[^/]*$/, "");
    var target = alt.getAttribute("href").replace(/^https?:\/\/[^/]+\/[^/]+\//, "");
    var depth = (document.querySelector('link[rel="stylesheet"][href$="style.css"]') || { getAttribute: function () { return "style.css"; } })
      .getAttribute("href").replace(/style\.css$/, "");
    var box = document.createElement("p");
    box.className = "lang-offer";
    box.setAttribute("lang", "es");
    box.innerHTML = '¿Prefieres leer en español? <a href="' + depth + (target || "es/") + '">Ver esta página en español</a>' +
      '<button type="button">No, gracias</button>';
    box.querySelector("button").addEventListener("click", function () {
      try { localStorage.setItem("cardis-lang-offer", "no"); } catch (e) {}
      box.remove();
    });
    main.insertBefore(box, main.firstChild);
  } else if (!es && !alt && main) {
    // Return-to-Spanish banner: on an English-only page opened after visiting
    // a Spanish page, offer a one-click return to that previous Spanish page.
    var lastEsUrl = null;
    var dismissed = false;
    try {
      lastEsUrl = sessionStorage.getItem(LAST_ES_KEY);
      dismissed = sessionStorage.getItem(ES_RETURN_DISMISSED_KEY) === "1";
    } catch (e) {}
    if (lastEsUrl && /^\/(?!\/)/.test(lastEsUrl) && !dismissed) {
      var retBox = document.createElement("p");
      retBox.className = "lang-offer lang-return";
      retBox.setAttribute("lang", "es");
      retBox.appendChild(document.createTextNode("Esta página solo está disponible en inglés. "));
      var backLink = document.createElement("a");
      backLink.setAttribute("href", lastEsUrl);
      backLink.textContent = "Volver a la página anterior en español";
      retBox.appendChild(backLink);
      var dismissBtn = document.createElement("button");
      dismissBtn.type = "button";
      dismissBtn.textContent = "Cerrar";
      dismissBtn.addEventListener("click", function () {
        try { sessionStorage.setItem(ES_RETURN_DISMISSED_KEY, "1"); } catch (e) {}
        retBox.remove();
      });
      retBox.appendChild(dismissBtn);
      main.insertBefore(retBox, main.firstChild);
    }
  }

  // Theme button in the top bar: switches light/dark and remembers the
  // choice (applied early by the snippet in each page's head). Without
  // JavaScript the button stays hidden and the system theme applies.
  var themeBtn = document.querySelector("nav.top .theme");
  if (themeBtn) {
    themeBtn.hidden = false;
    var current = function () {
      var set = document.documentElement.getAttribute("data-theme");
      if (set) return set;
      return window.matchMedia && matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
    };
    var label = function () { themeBtn.setAttribute("aria-pressed", String(current() === "light")); };
    label();
    themeBtn.addEventListener("click", function () {
      var next = current() === "light" ? "dark" : "light";
      document.documentElement.setAttribute("data-theme", next);
      try { localStorage.setItem("cardis-theme", next); } catch (e) {}
      label();
      document.dispatchEvent(new CustomEvent("cardis-theme"));
    });
  }

  // Start downloading the viewer's files when a visitor points at, focuses
  // or touches a link to it, so it opens sooner. The browser keeps them for
  // the next page; nothing runs here. Skipped when the visitor asks to
  // save data, and on the viewer itself.
  var here = document.currentScript && document.currentScript.src;
  if (here && !/\/viewer\.html/.test(location.pathname)) {
    var root = new URL("./", here);
    var VIEWER_FILES = ["viewer.js", "three.module.min.js", "pkg/port.js", "pkg/port_bg.wasm", "assembly_ui.js",
      "assembly_scene.js", "cadviews.js", "catalog.js", "gate.js", "ingest.js", "submarine.js", "viewer.css", "i18n.js"];
    var warmed = false;
    var warm = function () {
      if (warmed) return;
      warmed = true;
      if (navigator.connection && navigator.connection.saveData) return;
      VIEWER_FILES.forEach(function (f) {
        var l = document.createElement("link");
        l.rel = "prefetch";
        l.href = new URL("viewer/" + f, root).href;
        document.head.appendChild(l);
      });
    };
    ["pointerover", "focusin", "touchstart", "dragenter"].forEach(function (type) {
      document.addEventListener(type, function (e) {
        // A file dragged over the page is on its way to the viewer too.
        if (e.type === "dragenter") { warm(); return; }
        var a = e.target && e.target.closest && e.target.closest('a[href*="viewer.html"]');
        if (a) warm();
      }, { capture: true, passive: true });
    });
  }
  // Responsive disclosure sections (roadmap & site map on home pages):
  // open by default on desktop and without JS, collapsed initially on narrow
  // viewports (<= 720px) so mobile scroll stays short without hiding content.
  var disclosures = document.querySelectorAll("details.sm-disclosure");
  if (disclosures.length && window.matchMedia) {
    var narrowMq = window.matchMedia("(max-width: 720px)");
    var syncDisclosures = function () {
      disclosures.forEach(function (d) { d.open = !narrowMq.matches; });
    };
    syncDisclosures();
    if (narrowMq.addEventListener) narrowMq.addEventListener("change", syncDisclosures);
  }

  // Keyboard-focusable scroll regions (WCAG 2.2 SC 2.1.1):
  // Monitor code blocks and scrollable table containers with ResizeObserver
  // and MutationObserver. When content overflows in either axis, add
  // tabindex="0", role="region", and a localized aria-label; remove them
  // when content fits so non-overflowing containers do not add extra Tab stops.
  var SCROLL_SEL = "pre, .table-wrap, .ev-table-wrap, .md table, .md pre.md-code";
  var scrollLabels = es
    ? { table: "Tabla desplazable", code: "Bloque de código desplazable" }
    : { table: "Scrollable table", code: "Scrollable code block" };
  var observedScroll = typeof WeakSet === "function" ? new WeakSet() : null;

  var isTableScroll = function (el) {
    return el.tagName === "TABLE" ||
      (el.classList && (el.classList.contains("table-wrap") || el.classList.contains("ev-table-wrap")));
  };

  var syncScrollRegion = function (el) {
    if (!el || el.nodeType !== 1) return;
    var overflows = el.scrollWidth > el.clientWidth || el.scrollHeight > el.clientHeight;
    if (overflows) {
      if (el.getAttribute("tabindex") !== "0") el.setAttribute("tabindex", "0");
      if (!el.getAttribute("role")) {
        el.setAttribute("role", "region");
        el.setAttribute("data-scroll-role", "1");
      }
      if (!el.getAttribute("aria-label") || el.getAttribute("data-scroll-label") === "1") {
        el.setAttribute("aria-label", isTableScroll(el) ? scrollLabels.table : scrollLabels.code);
        el.setAttribute("data-scroll-label", "1");
      }
    } else {
      if (el.getAttribute("tabindex") === "0") el.removeAttribute("tabindex");
      if (el.getAttribute("data-scroll-role") === "1") {
        el.removeAttribute("role");
        el.removeAttribute("data-scroll-role");
      }
      if (el.getAttribute("data-scroll-label") === "1") {
        el.removeAttribute("aria-label");
        el.removeAttribute("data-scroll-label");
      }
    }
  };

  var scrollRO = typeof ResizeObserver === "function"
    ? new ResizeObserver(function (entries) {
        entries.forEach(function (entry) { syncScrollRegion(entry.target); });
      })
    : null;

  var registerScrollEl = function (el) {
    if (!el || el.nodeType !== 1) return;
    if (scrollRO && (!observedScroll || !observedScroll.has(el))) {
      if (observedScroll) observedScroll.add(el);
      scrollRO.observe(el);
    }
    syncScrollRegion(el);
  };

  var syncAllScrollRegions = function () {
    document.querySelectorAll(SCROLL_SEL).forEach(registerScrollEl);
  };

  var pendingSync = false;
  var scheduleScrollSync = function () {
    if (pendingSync) return;
    pendingSync = true;
    var run = function () {
      pendingSync = false;
      syncAllScrollRegions();
    };
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(run);
    else setTimeout(run, 0);
  };

  syncAllScrollRegions();
  window.addEventListener("load", syncAllScrollRegions);
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(syncAllScrollRegions);
  }
  if (typeof MutationObserver === "function" && document.body) {
    new MutationObserver(function (mutations) {
      var relevant = false;
      for (var i = 0; i < mutations.length; i++) {
        var m = mutations[i];
        if (m.type === "characterData" || (m.addedNodes && m.addedNodes.length) || (m.removedNodes && m.removedNodes.length)) {
          relevant = true;
          break;
        }
      }
      if (relevant) scheduleScrollSync();
    }).observe(document.body, { childList: true, subtree: true, characterData: true });
  }
})();
