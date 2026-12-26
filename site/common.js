/* Shared behaviour for the CARDIS Pages site. The top bar and footer are plain
   HTML written into every page by scripts/site_chrome.py, so they work without
   JavaScript; this file only adds the Copy buttons on code blocks:
   <div class="codebox"><button class="copy">…</button><pre>…</pre></div> */
(function () {
  var es = document.documentElement.lang === "es";
  var words = es ? { copy: "Copiar", done: "Copiado", fail: "No se pudo copiar" }
                 : { copy: "Copy", done: "Copied", fail: "Copy failed" };
  document.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest(".copy") : null;
    if (!b) return;
    var pre = b.parentNode.querySelector("pre");
    var text = Array.prototype.map.call(pre.querySelectorAll(".cmd"), function (n) { return n.textContent; }).join("\n") || pre.textContent;
    var done = function (ok) { b.textContent = ok ? words.done : words.fail; setTimeout(function () { b.textContent = words.copy; }, 1600); };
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
})();
