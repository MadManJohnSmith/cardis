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
        html.push(
          '<pre class="md-code">' +
            (lang ? '<span class="lang">' + esc(lang) + "</span>" : "") +
            "<code>" +
            esc(buf.join("\n")) +
            "</code></pre>"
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
    "docs/results.md": "results.html",
    "docs/architecture.md": "docs.html#architecture",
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

  var api = { renderMarkdown: renderMarkdown, inline: inline, slug: slug, siteRoute: siteRoute };
  /* global module, window */
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api; // node (smoke tests)
  } else if (typeof window !== "undefined") {
    window.MD = api; // browser
  }
})();
