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
    // A native modal dialog makes the rest of the page inert, so polite messages
    // go to the live region mounted inside the open dialog.
    var inDialog = !assertive && document.querySelector
      ? document.querySelector("dialog[open] [data-status-live]")
      : null;
    var el = inDialog || ensureLiveRegion(kind);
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

  // Shared overlay focus-trap and reference-counted background inert manager
  // (WCAG 2.2 SC 2.4.3 / G59 / F85, SC 2.1.1 / G90 / G202, SC 2.1.2 / G21).
  var FOCUSABLE_SEL =
    'a[href], area[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), ' +
    'select:not([disabled]), textarea:not([disabled]), summary, iframe, ' +
    '[tabindex]:not([tabindex="-1"]), [contenteditable="true"]';
  var EXEMPT_INERT_TAGS = { SCRIPT: 1, STYLE: 1, LINK: 1, TEMPLATE: 1 };
  var inertRefs = typeof WeakMap === "function" ? new WeakMap() : new Map();
  var activeOverlays = [];
  var overlayKeydownAttached = false;

  function supportsNativeInert() {
    return typeof HTMLElement !== "undefined" && !!HTMLElement.prototype && ("inert" in HTMLElement.prototype);
  }

  function isExemptFromInert(el) {
    if (!el || el.nodeType !== 1) return true;
    if (EXEMPT_INERT_TAGS[el.tagName]) return true;
    if (el.id === "cardis-status-live" || el.id === "cardis-alert-live") return true;
    if (typeof el.contains === "function") {
      if (regions.polite && el.contains(regions.polite)) return true;
      if (regions.assertive && el.contains(regions.assertive)) return true;
    }
    return false;
  }

  function addInertRef(el) {
    var state = inertRefs.get(el);
    if (!state) {
      state = {
        count: 0,
        hadInert: Boolean(el.inert),
        hadInertAttr: typeof el.hasAttribute === "function" ? el.hasAttribute("inert") : false,
        prevAriaHidden: typeof el.getAttribute === "function" ? el.getAttribute("aria-hidden") : null,
        usedAriaFallback: false,
      };
      inertRefs.set(el, state);
    }
    state.count += 1;
    if (state.count === 1) {
      el.inert = true;
      if (!supportsNativeInert()) {
        state.usedAriaFallback = true;
        if (typeof el.setAttribute === "function") {
          el.setAttribute("aria-hidden", "true");
        }
      }
    }
  }

  function releaseInertRef(el) {
    var state = inertRefs.get(el);
    if (!state) return;
    state.count -= 1;
    if (state.count > 0) return;
    inertRefs.delete(el);
    el.inert = state.hadInert;
    if (!state.hadInert && !state.hadInertAttr && typeof el.removeAttribute === "function") {
      el.removeAttribute("inert");
    }
    if (state.usedAriaFallback) {
      if (state.prevAriaHidden === null) {
        if (typeof el.removeAttribute === "function") el.removeAttribute("aria-hidden");
      } else if (typeof el.setAttribute === "function") {
        el.setAttribute("aria-hidden", state.prevAriaHidden);
      }
    }
  }

  function isElementVisibleInOverlay(el, root) {
    if (!el || el.nodeType !== 1 || el.disabled) return false;
    var node = el;
    while (node) {
      if (node.hidden || (typeof node.hasAttribute === "function" && node.hasAttribute("hidden"))) {
        return false;
      }
      if (node.inert) return false;
      if (typeof window.getComputedStyle === "function") {
        try {
          var style = window.getComputedStyle(node);
          if (style && (style.display === "none" || style.visibility === "hidden")) return false;
        } catch (e) {}
      }
      if (node === root) break;
      var parent = node.parentNode;
      if (parent && parent.tagName === "DETAILS" && !parent.open && node.tagName !== "SUMMARY") {
        return false;
      }
      node = parent;
    }
    return true;
  }

  function getFocusableElements(root) {
    if (!root || typeof root.querySelectorAll !== "function") return [];
    var candidates = Array.prototype.slice.call(root.querySelectorAll(FOCUSABLE_SEL));
    var visible = candidates.filter(function (el) {
      return isElementVisibleInOverlay(el, root);
    });
    // Exclude unchecked radio buttons when another radio in the same group is checked.
    var checkedRadios = {};
    visible.forEach(function (el) {
      if (el.tagName === "INPUT" && el.type === "radio" && el.name && el.checked) {
        checkedRadios[el.name] = true;
      }
    });
    return visible.filter(function (el) {
      if (el.tagName === "INPUT" && el.type === "radio" && el.name && !el.checked && checkedRadios[el.name]) {
        return false;
      }
      return true;
    });
  }

  function handleOverlayKeydown(ev) {
    if (!activeOverlays.length) return;
    var top = activeOverlays[activeOverlays.length - 1];
    if (!top || !top.active) return;

    if (ev.key === "Escape") {
      ev.preventDefault();
      if (typeof ev.stopPropagation === "function") ev.stopPropagation();
      if (typeof top.canClose === "function" && !top.canClose()) return;
      if (typeof top.onRequestClose === "function") {
        top.onRequestClose();
      } else {
        top.deactivate({ restoreFocus: true });
      }
      return;
    }

    if (ev.key === "Tab") {
      var scope = top.focusContainer || top.container;
      var focusable = getFocusableElements(scope);
      if (!focusable.length) {
        ev.preventDefault();
        return;
      }
      var first = focusable[0];
      var last = focusable[focusable.length - 1];
      var activeEl = document.activeElement;
      var inside = scope && typeof scope.contains === "function" ? scope.contains(activeEl) : false;
      if (ev.shiftKey) {
        if (!inside || activeEl === first) {
          ev.preventDefault();
          if (typeof last.focus === "function") last.focus();
        }
      } else {
        if (!inside || activeEl === last) {
          ev.preventDefault();
          if (typeof first.focus === "function") first.focus();
        }
      }
    }
  }

  function ensureOverlayKeydownListener() {
    if (overlayKeydownAttached) return;
    document.addEventListener("keydown", handleOverlayKeydown, true);
    overlayKeydownAttached = true;
  }

  function maybeDetachOverlayKeydownListener() {
    if (!overlayKeydownAttached || activeOverlays.length > 0) return;
    if (typeof document.removeEventListener === "function") {
      document.removeEventListener("keydown", handleOverlayKeydown, true);
      overlayKeydownAttached = false;
    }
  }

  function activateOverlay(container, options) {
    if (!container) {
      return {
        isActive: function () { return false; },
        deactivate: function () {},
      };
    }
    var opts = options || {};
    var affected = [];
    var entry = {
      active: true,
      container: container,
      focusContainer: opts.focusContainer || container,
      returnFocus: opts.returnFocus !== undefined ? opts.returnFocus : document.activeElement,
      onRequestClose: typeof opts.onRequestClose === "function" ? opts.onRequestClose : null,
      canClose: typeof opts.canClose === "function" ? opts.canClose : null,
      deactivate: null,
    };

    function deactivate(deactivateOpts) {
      if (!entry.active) return;
      entry.active = false;
      var dOpts = deactivateOpts || {};
      var shouldRestore = dOpts.restoreFocus !== false;
      var idx = activeOverlays.indexOf(entry);
      if (idx !== -1) activeOverlays.splice(idx, 1);
      maybeDetachOverlayKeydownListener();
      for (var i = affected.length - 1; i >= 0; i--) {
        releaseInertRef(affected[i]);
      }
      affected.length = 0;
      if (shouldRestore && entry.returnFocus && typeof entry.returnFocus.focus === "function") {
        entry.returnFocus.focus();
      }
    }

    entry.deactivate = deactivate;

    try {
      var cur = container;
      while (cur && cur !== document.body && cur.parentNode) {
        var parent = cur.parentNode;
        var children = parent.children || parent.childNodes || [];
        for (var i = 0; i < children.length; i++) {
          var sib = children[i];
          if (!sib || sib === cur || sib.nodeType !== 1) continue;
          if (isExemptFromInert(sib)) continue;
          addInertRef(sib);
          affected.push(sib);
        }
        cur = parent;
      }

      activeOverlays.push(entry);
      ensureOverlayKeydownListener();

      if (opts.initialFocus !== null) {
        var target = opts.initialFocus;
        if (typeof target === "function") target = target();
        if (!target) {
          var focusable = getFocusableElements(entry.focusContainer);
          target = focusable.length ? focusable[0] : null;
        }
        if (target && typeof target.focus === "function") {
          target.focus();
        }
      }
    } catch (err) {
      deactivate({ restoreFocus: false });
      throw err;
    }

    return {
      isActive: function () { return entry.active; },
      deactivate: deactivate,
    };
  }

  window.CARDIS = window.CARDIS || {};
  window.CARDIS.announceStatus = announceStatus;
  window.CARDIS.activateOverlay = activateOverlay;

  document.addEventListener("click", function (e) {
    var b = e.target.closest ? e.target.closest(".copy") : null;
    if (!b) return;
    var box = b.closest ? b.closest(".codebox") : null;
    var pre = (box && box.querySelector ? box.querySelector("pre") : null) ||
      (b.parentNode && b.parentNode.querySelector ? b.parentNode.querySelector("pre") : null);
    if (!pre) return;
    var cmdText = pre.querySelectorAll
      ? Array.prototype.map.call(pre.querySelectorAll(".cmd"), function (n) { return n.textContent; }).join("\n")
      : "";
    var codeEl = !cmdText && pre.querySelector ? pre.querySelector("code") : null;
    var text = cmdText || (codeEl ? codeEl.textContent : pre.textContent);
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
      document.dispatchEvent(new CustomEvent("cardis-theme"));
    });
  }

  // Top-bar disclosure menus (<details> for Research and the mobile drawer):
  // they open and close natively without JavaScript; this adds Escape, outside
  // click, and focus-exit dismissal for desktop .nav-menu, and full modal focus
  // trapping + background inert isolation for the mobile .nav-drawer.
  var navMenus = Array.prototype.slice.call(document.querySelectorAll("nav.top details"));
  if (navMenus.length) {
    var drawerOverlays = typeof WeakMap === "function" ? new WeakMap() : new Map();

    var isNavDrawer = function (menu) {
      return !!(menu && menu.classList && menu.classList.contains("nav-drawer"));
    };

    var closeDrawer = function (menu, opts) {
      var restore = !opts || opts.restoreFocus !== false;
      var handle = drawerOverlays.get(menu);
      drawerOverlays.delete(menu);
      if (menu.open) menu.open = false;
      if (handle) {
        handle.deactivate({ restoreFocus: restore });
      } else if (restore) {
        var summary = menu.querySelector("summary");
        if (summary && typeof summary.focus === "function") summary.focus();
      }
    };

    navMenus.forEach(function (menu) {
      var drawer = isNavDrawer(menu);
      menu.addEventListener("toggle", function () {
        if (menu.open) {
          navMenus.forEach(function (other) {
            if (other !== menu && other.open) {
              if (isNavDrawer(other)) closeDrawer(other, { restoreFocus: false });
              else other.open = false;
            }
          });
          if (drawer) {
            var prev = drawerOverlays.get(menu);
            var summary = menu.querySelector("summary");
            var firstLink = menu.querySelector(".drawer-panel a[href], .drawer-panel button:not([disabled])");
            var next = activateOverlay(menu, {
              returnFocus: summary,
              initialFocus: firstLink || summary,
              onRequestClose: function () {
                closeDrawer(menu, { restoreFocus: true });
              },
            });
            drawerOverlays.set(menu, next);
            if (prev) prev.deactivate({ restoreFocus: false });
          }
        } else if (drawer) {
          var existing = drawerOverlays.get(menu);
          if (existing) {
            drawerOverlays.delete(menu);
            existing.deactivate({ restoreFocus: true });
          }
        }
      });

      if (drawer) {
        menu.addEventListener("click", function (e) {
          if (!menu.open) return;
          var link = e.target && e.target.closest ? e.target.closest("a[href]") : null;
          if (link && menu.contains(link)) {
            closeDrawer(menu, { restoreFocus: false });
          }
        });
      } else {
        menu.addEventListener("focusout", function (e) {
          if (menu.open && e.relatedTarget && !menu.contains(e.relatedTarget)) {
            menu.open = false;
          }
        });
      }
    });
    document.addEventListener("click", function (e) {
      navMenus.forEach(function (menu) {
        if (!menu.open || menu.contains(e.target)) return;
        if (isNavDrawer(menu)) {
          closeDrawer(menu, { restoreFocus: true });
        } else {
          menu.open = false;
        }
      });
    });
    document.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      navMenus.forEach(function (menu) {
        if (!menu.open || isNavDrawer(menu)) return;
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
    var VIEWER_FILES = ["viewer.js", "viewer_core.js", "three.module.min.js", "pkg/port.js", "pkg/port_bg.wasm", "assembly_ui.js",
      "assembly_scene.js", "cadviews.js", "catalog.js", "display_snapshot.js", "gate.js", "html_escape.js", "ingest.js", "submarine.js", "viewer.css", "i18n.js", "i18n_helper.js"];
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
