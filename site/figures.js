/* Fills the site's headline figures from the published measurement history, so
   nobody has to retype them after a run. fitness.js carries both documents:
   window.FITNESS_HISTORY (accepted runs), window.HELDOUT_V2 (never-seen parts) and
   window.BASELINES (fitness/baselines.json, for the exact STEP figures),
   injected by scripts/publish_fitness.py. Each figure in the HTML keeps its last
   committed value as text, so the page still reads right without the data.
   Markup: <span data-fig="l2.pct">92.69</span>, <b data-bar="l2.pct" style="width:92.69%">. */
(function () {
  var runs = window.FITNESS_HISTORY && window.FITNESS_HISTORY.runs || [];
  var last = runs.length ? runs[runs.length - 1] : null;
  var v2 = window.HELDOUT_V2 || null;
  var F = {};
  if (last) {
    var day = last.timestamp.slice(0, 10);
    F["l1.clean"] = last.dev.clean; F["l1.total"] = last.dev.total; F["l1.pct"] = last.dev.pct; F["l1.date"] = day;
    if (last.l2 && last.l2.dev) {
      var l2 = last.l2.dev;
      F["l2.pass"] = l2.pass; F["l2.total"] = l2.total; F["l2.pct"] = l2.pct; F["l2.fail"] = l2.total - l2.pass; F["l2.date"] = day;
    }
    if (last.l2 && last.l2["held-out"]) {
      F["ho.pass"] = last.l2["held-out"].pass; F["ho.total"] = last.l2["held-out"].total;
    }
    if (last.l3 && last.l3.by_outcome) {
      var o = last.l3.by_outcome;
      F["l3.decoded"] = o.decoded; F["l3.negative"] = o["documented-negative"]; F["l3.open"] = o["documented-open"]; F["l3.total"] = last.l3.total;
    }
  }
  var base = window.BASELINES || null;
  if (base && base["exact-dev"]) {
    var ex = base["exact-dev"];
    F["exact.count"] = ex.count; F["exact.total"] = ex.total; F["exact.pct"] = Number(ex.pct); F["exact.date"] = ex.measured;
    var prev = null;
    for (var id in base) {
      if (base[id].superseded_by === "exact-dev" && (!prev || base[id].measured > prev.measured)) prev = base[id];
    }
    if (prev) F["exact.prev"] = prev.count;
  }
  if (base && base["parity-wasm-dev"]) {
    var pw = base["parity-wasm-dev"];
    F["parity.count"] = pw.count; F["parity.total"] = pw.total; F["parity.date"] = pw.measured; F["parity.commit"] = pw.commit;
  }
  if (v2) {
    F["v2.pass"] = v2.l2.pass; F["v2.total"] = v2.l2.total; F["v2.pct"] = v2.l2.pct; F["v2.owners"] = v2.owners; F["v2.date"] = v2.timestamp.slice(0, 10);
  }
  function fmt(key, v) {
    if (/\.pct$/.test(key)) return Number(v).toFixed(2);
    if (typeof v === "number") return v.toLocaleString("en-US");
    return String(v);
  }
  var nodes = document.querySelectorAll("[data-fig]");
  for (var i = 0; i < nodes.length; i++) {
    var k = nodes[i].getAttribute("data-fig");
    if (F[k] !== undefined) nodes[i].textContent = fmt(k, F[k]);
  }
  var bars = document.querySelectorAll("[data-bar]");
  for (var j = 0; j < bars.length; j++) {
    var b = bars[j].getAttribute("data-bar");
    if (F[b] !== undefined) bars[j].style.width = Number(F[b]) + "%";
  }
})();
