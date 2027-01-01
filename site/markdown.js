/* Minimal markdown renderer for the site's docs pages — the subset the
   committed docs use: #/##/###/#### headings, fenced code, pipe tables,
   lists (two levels), blockquotes, hr, and inline code/bold/italic/links.
   HTML in the source is escaped, never interpreted.

   renderMarkdown(text, opts) takes optional opts:
     path  — the document's path in the repository (e.g. "docs/results.md"),
             so relative links resolve the way they do on GitHub;
     route — function(repoPath) returning a local page href for documents
             the site publishes, or null to link to the file on GitHub.
   Headings get GitHub-style ids so in-document anchors keep working. */
(function () {
  "use strict";

  function esc(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  var REPO = "https://github.com/MadManJohnSmith/cardis/blob/main/";
  var ctx = { path: "", route: null };

  function slug(text) {
    return text.toLowerCase().replace(/<[^>]+>/g, "").replace(/&[a-z]+;/g, "")
      .replace(/[^a-z0-9 _-]/g, "").trim().replace(/ /g, "-");
  }

  function resolve(href) {
    if (/^[a-z][a-z0-9+.-]*:/i.test(href)) return href;
    if (href.charAt(0) === "#") return href;
    var hash = "";
    var k = href.indexOf("#");
    if (k >= 0) { hash = href.slice(k); href = href.slice(0, k); }
    var base = ctx.path ? ctx.path.split("/").slice(0, -1) : [];
    var parts = base.concat(href.split("/"));
    var out = [];
    parts.forEach(function (p) {
      if (p === "..") out.pop();
      else if (p && p !== ".") out.push(p);
    });
    var repoPath = out.join("/");
    var local = ctx.route ? ctx.route(repoPath, hash) : null;
    return local || REPO + repoPath + hash;
  }

  function inline(s) {
    var out = esc(s);
    out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
    out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    out = out.replace(/\*([^*]+)\*/g, "<em>$1</em>");
    out = out.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, function (_, label, href) {
      var target = ctx.path || ctx.route ? resolve(href.replace(/&amp;/g, "&")) : href;
      var ext = /^https?:/.test(target) ? ' rel="noopener"' : "";
      return '<a href="' + target.replace(/&(?!amp;)/g, "&amp;").replace(/"/g, "&quot;") + '"' + ext + ">" + label + "</a>";
    });
    return out;
  }

  function renderMarkdown(text, opts) {
    ctx = { path: (opts && opts.path) || "", route: (opts && opts.route) || null };
    var headingOffset = (opts && typeof opts.headingOffset === "number" && opts.headingOffset > 0)
      ? Math.floor(opts.headingOffset)
      : 0;
    var lastHeading = "";
    var lines = text.replace(/\r\n/g, "\n").split("\n");
    var html = [];
    var i = 0;
    while (i < lines.length) {
      var line = lines[i];

      if (/^\s*```/.test(line)) {
        var lang = line.replace(/^\s*```/, "").trim();
        var buf = [];
        i++;
        while (i < lines.length && !/^\s*```/.test(lines[i])) {
          buf.push(lines[i]);
          i++;
        }
        i++; // closing fence (or EOF)
        var esDoc = isSpanish(opts && opts.document);
        var copyLabel = esDoc ? "Copiar" : "Copy";
        var safeLang = lang ? esc(lang).replace(/"/g, "&quot;") : "";
        var label = lang
          ? safeLang + (esDoc ? " bloque de código" : " code block")
          : (esDoc ? "Bloque de código" : "Code block");
        var copyAria = lang
          ? (esDoc ? "Copiar código " + safeLang : "Copy " + safeLang + " code")
          : (esDoc ? "Copiar código" : "Copy code");
        html.push(
          '<div class="codebox md-codebox">' +
            '<div class="md-code-head">' +
              (lang ? '<span class="lang">' + esc(lang) + "</span>" : '<span class="lang" aria-hidden="true"></span>') +
              '<button class="copy" type="button" aria-label="' + copyAria + '">' + copyLabel + "</button>" +
            "</div>" +
            '<pre class="md-code" tabindex="0" role="region" aria-label="' + label + '"><code>' +
              esc(buf.join("\n")) +
            "</code></pre>" +
          "</div>"
        );
        continue;
      }

      var h = line.match(/^(#{1,6})\s+(.*)$/);
      if (h) {
        var level = Math.min(6, h[1].length + headingOffset);
        var hText = inline(h[2]);
        lastHeading = hText.replace(/<[^>]+>/g, "").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").trim();
        html.push("<h" + level + ' id="' + slug(hText) + '">' + hText + "</h" + level + ">");
        i++;
        continue;
      }

      if (/^\s*(---+|\*\*\*+)\s*$/.test(line)) {
        html.push("<hr>");
        i++;
        continue;
      }

      if (/^\s*\|/.test(line) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|?\s*$/.test(lines[i + 1])) {
        var cells = function (row) {
          return row.trim().replace(/^\|/, "").replace(/\|$/, "").split("|");
        };
        var head = cells(line);
        i += 2;
        var body = [];
        while (i < lines.length && /^\s*\|/.test(lines[i])) {
          body.push(cells(lines[i]));
          i++;
        }
        var capText = lastHeading ? lastHeading + " table" : "Data table";
        html.push(
          '<table><caption class="sr">' + esc(capText) + "</caption><thead><tr>" +
            head.map(function (c) { return '<th scope="col">' + inline(c.trim()) + "</th>"; }).join("") +
            "</tr></thead><tbody>" +
            body
              .map(function (r) {
                return "<tr>" + head.map(function (_, k) { return "<td>" + inline((r[k] || "").trim()) + "</td>"; }).join("") + "</tr>";
              })
              .join("") +
            "</tbody></table>"
        );
        continue;
      }

      if (/^\s*([-*+]\s|\d+\.\s)/.test(line)) {
        var ordered = /^\s*\d+\./.test(line);
        var items = [];
        while (i < lines.length && /^\s*([-*+]\s|\d+\.\s)/.test(lines[i])) {
          var indent = (lines[i].match(/^\s*/) || [""])[0].length;
          var content = lines[i].replace(/^\s*([-*+]|\d+\.)\s+/, "");
          var sub = indent >= 2 ? " class='md-sub'" : "";
          items.push("<li" + sub + ">" + inline(content) + "</li>");
          i++;
        }
        var tag = ordered ? "ol" : "ul";
        html.push("<" + tag + ">" + items.join("") + "</" + tag + ">");
        continue;
      }

      if (/^\s*>\s?/.test(line)) {
        var quote = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
          quote.push(lines[i].replace(/^\s*>\s?/, ""));
          i++;
        }
        html.push("<blockquote>" + inline(quote.join(" ")) + "</blockquote>");
        continue;
      }

      if (!line.trim()) {
        i++;
        continue;
      }

      var para = [];
      while (i < lines.length && lines[i].trim() && !/^\s*(#{1,6}\s|```|\||[-*+]\s|\d+\.\s|>)/.test(lines[i])) {
        para.push(lines[i].trim());
        i++;
      }
      html.push("<p>" + inline(para.join(" ")) + "</p>");
    }
    return html.join("\n");
  }

  /* Where the site shows each published document (see PROJECT_DOCS and
     FORMAT_DOCS_DIRNAME in scripts/publish_fitness.py). */
  var SITE_DOCS = {
    "docs/viewer-manual.md": "docs.html#viewer-manual",
    "docs/supported-formats.md": "docs.html#supported-formats",
    "docs/cli-reference.md": "docs.html#cli-reference",
    "docs/troubleshooting.md": "docs.html#troubleshooting",
    "docs/results.md": "results.html",
    "docs/architecture.md": "docs.html#architecture",
    "docs/cli-and-python.md": "docs.html#cli-and-python",
    "docs/ROADMAP.md": "docs.html#roadmap",
    "docs/exact-step-progress.md": "docs.html#exact-step-progress",
    "docs/releases/v1.0.md": "docs.html#release-1.0",
  };
  function siteRoute(repoPath, hash) {
    if (SITE_DOCS[repoPath]) {
      var page = SITE_DOCS[repoPath];
      return page.indexOf("#") < 0 && hash ? page + hash : page;
    }
    var m = repoPath.match(/^docs\/format\/([A-Za-z0-9_.-]+)\.md$/);
    return m ? "docs.html#format/" + m[1] : null;
  }

  function isSpanish(doc) {
    var d = doc || (typeof document !== "undefined" ? document : null);
    return Boolean(d && d.documentElement && d.documentElement.lang === "es");
  }

  function statusText(key, params, doc) {
    var es = isSpanish(doc);
    var p = params || {};
    switch (key) {
      case "loading":
        if (p.title) return es ? "Cargando " + p.title + "…" : "Loading " + p.title + "…";
        return es ? "Cargando documento…" : "Loading document…";
      case "loaded":
        if (p.title) return es ? "Cargado: " + p.title + "." : "Loaded " + p.title + ".";
        return es ? "Documento cargado." : "Document loaded.";
      case "loadingResults":
        return es ? "Cargando los resultados completos…" : "Loading the full results…";
      case "loadedResults":
        return es ? "Resultados técnicos completos cargados." : "Full technical results loaded.";
      case "searching":
        return es ? "Buscando en la documentación…" : "Searching documentation…";
      case "searchResults": {
        var count = typeof p.count === "number" ? p.count : 0;
        var q = p.query || "";
        var suffix = p.capped ? "+" : "";
        if (count === 0) {
          return es ? 'Sin resultados para "' + q + '".' : 'No matches for "' + q + '".';
        }
        if (count === 1 && !p.capped) {
          return es ? '1 resultado para "' + q + '".' : '1 match for "' + q + '".';
        }
        return es
          ? count + suffix + ' resultados para "' + q + '".'
          : count + suffix + ' matches for "' + q + '".';
      }
      case "loadError": {
        var target = p.target || (es ? "el documento" : "the document");
        var reason = p.reason ? " (" + p.reason + ")" : "";
        return es
          ? "No se pudo cargar " + target + reason + "."
          : "Could not load " + target + reason + ".";
      }
      default:
        return "";
    }
  }

  var statusTimers = typeof WeakMap !== "undefined" ? new WeakMap() : null;

  function announceStatus(el, message, opts) {
    if (!el) return;
    if (statusTimers && statusTimers.has(el)) {
      clearTimeout(statusTimers.get(el));
      statusTimers.delete(el);
    }
    var text = message == null ? "" : String(message);
    if (!text) {
      el.textContent = "";
      return;
    }
    if (opts && opts.immediate) {
      el.textContent = text;
      return;
    }
    el.textContent = "";
    var timerId = setTimeout(function () {
      if (statusTimers) statusTimers.delete(el);
      el.textContent = text;
    }, 0);
    if (statusTimers) statusTimers.set(el, timerId);
  }

  function decodeFragment(raw) {
    var id = String(raw || "").replace(/^#/, "");
    if (!id) return "";
    try {
      return decodeURIComponent(id);
    } catch (e) {
      return id;
    }
  }

  function preferredScrollBehavior(opts) {
    if (opts && opts.behavior) return opts.behavior;
    if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
      try {
        if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return "auto";
      } catch (e) {}
    }
    return "smooth";
  }

  function focusTarget(target, opts) {
    var options = opts || {};
    var doc = options.document || (typeof document !== "undefined" ? document : null);
    var el = null;

    if (typeof target === "string") {
      var id = decodeFragment(target);
      if (id && doc && typeof doc.getElementById === "function") {
        el = doc.getElementById(id);
      }
    } else if (target && typeof target === "object") {
      el = target;
    }

    if (!el && options.container) {
      if (typeof options.container.querySelector === "function") {
        el = options.container.querySelector("h1, h2, h3, h4, h5, h6");
      }
      if (!el) el = options.container;
    }
    if (!el) return null;

    if (typeof el.hasAttribute === "function" && typeof el.setAttribute === "function") {
      if (!el.hasAttribute("tabindex")) {
        el.setAttribute("tabindex", "-1");
      }
    }

    if (options.scroll !== false && typeof el.scrollIntoView === "function") {
      var behavior = preferredScrollBehavior(options);
      try {
        el.scrollIntoView({ behavior: behavior, block: options.block || "start" });
      } catch (e) {
        el.scrollIntoView();
      }
    }

    if (typeof el.focus === "function") {
      try {
        el.focus({ preventScroll: true });
      } catch (e) {
        el.focus();
      }
    }
    return el;
  }

  function bindAnchorFocus(root, opts) {
    if (!root || typeof root.addEventListener !== "function") return null;
    var options = opts || {};
    var handler = function (e) {
      if (!e || e.defaultPrevented) return;
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || (typeof e.button === "number" && e.button !== 0)) return;
      var target = e.target;
      if (!target || typeof target.closest !== "function") return;
      var a = target.closest("a[href^='#']");
      if (!a) return;
      if (options.ignoreSelector && a.closest(options.ignoreSelector)) return;
      var href = a.getAttribute("href") || "";
      var id = decodeFragment(href);
      if (!id) return;
      var doc = options.document || (typeof document !== "undefined" ? document : null);
      var dest = doc && typeof doc.getElementById === "function" ? doc.getElementById(id) : null;
      if (!dest) return;
      e.preventDefault();
      if (options.updateHash && typeof history !== "undefined" && typeof history.pushState === "function") {
        var nextHash = "#" + encodeURIComponent(id);
        if (typeof location === "undefined" || location.hash !== href) {
          try {
            history.pushState(null, "", href || nextHash);
          } catch (err) {}
        }
      }
      focusTarget(dest, {
        document: doc,
        scroll: options.scroll !== false,
        behavior: options.behavior,
        block: options.block,
      });
    };
    root.addEventListener("click", handler);
    return handler;
  }

  function setActiveLink(container, activeId, opts) {
    if (!container || typeof container.querySelectorAll !== "function") return null;
    var options = opts || {};
    var selector = options.selector || "a[data-id]";
    var activeClass = options.activeClass || "active";
    var currentVal = options.current || "page";
    var links = container.querySelectorAll(selector);
    var matched = null;
    for (var i = 0; i < links.length; i++) {
      var a = links[i];
      var id = a.dataset && a.dataset.id !== undefined ? a.dataset.id : (typeof a.getAttribute === "function" ? a.getAttribute("data-id") : null);
      var isActive = activeId !== null && activeId !== undefined && id === activeId;
      if (a.classList && typeof a.classList.toggle === "function") {
        a.classList.toggle(activeClass, isActive);
      }
      if (isActive) {
        if (typeof a.setAttribute === "function") a.setAttribute("aria-current", currentVal);
        matched = a;
      } else if (typeof a.removeAttribute === "function") {
        a.removeAttribute("aria-current");
      }
    }
    return matched;
  }

  function stripMarkdown(text) {
    var s = String(text || "");
    // Strip leading blockquote markers and heading hashes
    s = s.replace(/^\s*(?:>\s*)+/, "");
    s = s.replace(/^\s*#{1,6}\s+/, "");
    // Strip Markdown images and links, keeping visible label text
    s = s.replace(/!?\[([^\]]*)\]\([^)\s]+(?:\s+"[^"]*")?\)/g, "$1");
    // Strip inline code backticks
    s = s.replace(/`([^`]*)`/g, "$1").replace(/`/g, "");
    // Strip bold and italic markers without mangling snake_case identifiers
    s = s.replace(/\*\*([^*]+)\*\*/g, "$1");
    s = s.replace(/__([^_]+)__/g, "$1");
    s = s.replace(/\*([^*]+)\*/g, "$1");
    s = s.replace(/(^|[\s(])_([^_\n]+)_(?=[\s).,;:!?]|$)/g, "$1$2");
    // Strip table pipes and join cells cleanly
    if (s.indexOf("|") >= 0) {
      s = s.trim().replace(/^\|/, "").replace(/\|$/, "").replace(/\s*\|\s*/g, " · ");
    }
    return s.replace(/\s+/g, " ").trim();
  }

  var api = {
    renderMarkdown: renderMarkdown,
    inline: inline,
    stripMarkdown: stripMarkdown,
    slug: slug,
    siteRoute: siteRoute,
    isSpanish: isSpanish,
    statusText: statusText,
    announceStatus: announceStatus,
    focusTarget: focusTarget,
    bindAnchorFocus: bindAnchorFocus,
    setActiveLink: setActiveLink,
  };
  /* global module, window */
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api; // node (smoke tests)
  } else if (typeof window !== "undefined") {
    window.MD = api; // browser
  }
})();
