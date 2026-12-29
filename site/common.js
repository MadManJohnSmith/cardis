/* Shared behaviour for the CARDIS Pages site. The top bar and footer are plain
   HTML written into every page by scripts/site_chrome.py, so they work without
   JavaScript; this file only adds the Copy buttons on code blocks:
   <div class="codebox"><button class="copy">…</button><pre>…</pre></div> */
(function () {
  var es = document.documentElement.lang === "es";
  var words = es ? {
    copy: "Copiar", done: "Copiado", fail: "No se pudo copiar",
    themeLight: "Tema claro activado", themeDark: "Tema oscuro activado"
  } : {
    copy: "Copy", done: "Copied", fail: "Copy failed",
    themeLight: "Light theme active", themeDark: "Dark theme active"
  };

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
  window.cardisAnnounce = announceStatus;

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
      announceStatus(next === "light" ? words.themeLight : words.themeDark);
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
})();
