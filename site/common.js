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
      document.dispatchEvent(new CustomEvent("cardis-theme"));
    });
  }

  // Top-bar disclosure menus (<details> for Research and the mobile drawer):
  // they open and close natively without JavaScript; this adds Escape, outside
  // click, and focus-exit dismissal.
  var navMenus = Array.prototype.slice.call(document.querySelectorAll("nav.top details"));
  if (navMenus.length) {
    navMenus.forEach(function (menu) {
      menu.addEventListener("toggle", function () {
        if (!menu.open) return;
        navMenus.forEach(function (other) {
          if (other !== menu && other.open) other.open = false;
        });
      });
      menu.addEventListener("focusout", function (e) {
        if (menu.open && e.relatedTarget && !menu.contains(e.relatedTarget)) {
          menu.open = false;
        }
      });
    });
    document.addEventListener("click", function (e) {
      navMenus.forEach(function (menu) {
        if (menu.open && !menu.contains(e.target)) menu.open = false;
      });
    });
    document.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      navMenus.forEach(function (menu) {
        if (!menu.open) return;
        var summary = menu.querySelector("summary");
        menu.open = false;
        if (summary && summary.focus) summary.focus();
      });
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
