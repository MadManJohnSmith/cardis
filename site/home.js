/* Shared behaviour for the CARDIS landing pages (site/index.html and site/es/index.html):
   drop-zone handoff to the viewer, mobile floating CTA observer, header-byte canvas
   animation, and demo video autoplay observer. */
(function () {
  "use strict";
  const es = document.documentElement.lang === "es";
  const copy = es ? {
    invalid: "Ese archivo no es .CATPart, .CATProduct ni .zip.",
    opening: (label) => "Abriendo " + label + " en el visor…",
    files: (count) => count + " archivos",
    handoffErr: (href) => 'Este navegador no pudo pasar el archivo. <a href="' + href + '">Abre el visor</a> y suéltalo ahí.',
    pause: "Pausar animación",
    play: "Reanudar animación",
  } : {
    invalid: "That isn't a .CATPart, .CATProduct or .zip file.",
    opening: (label) => "Opening " + label + " in the viewer…",
    files: (count) => count + " files",
    handoffErr: (href) => 'This browser could not pass the file along. <a href="' + href + '">Open the viewer</a> and drop it there.',
    pause: "Pause animation",
    play: "Play animation",
  };

  // Drop zone: hand the files to the viewer through this browser's own storage, then open it.
  const zone = document.getElementById("dropzone"), input = document.getElementById("drop-input");
  const msg = document.getElementById("drop-msg"), pick = document.getElementById("drop-pick");
  if (zone && input && msg && pick) {
    const send = (list) => {
      const files = window.CardisHandoff.accept(list);
      if (!files.length) { msg.textContent = copy.invalid; return; }
      msg.textContent = copy.opening(files.length === 1 ? files[0].name : copy.files(files.length));
      window.CardisHandoff.put(files)
        .then(() => { location.href = zone.dataset.viewer + "?from-home"; })
        .catch(() => { msg.innerHTML = copy.handoffErr(zone.dataset.viewer); });
    };
    pick.addEventListener("click", () => input.click());
    input.addEventListener("change", () => send(input.files));
    const hasFiles = (e) => !!(e.dataTransfer && e.dataTransfer.types && Array.prototype.includes.call(e.dataTransfer.types, "Files"));
    ["dragenter", "dragover"].forEach((t) => document.addEventListener(t, (e) => { if (!hasFiles(e)) return; e.preventDefault(); zone.classList.add("over"); }));
    ["dragleave", "dragend"].forEach((t) => document.addEventListener(t, (e) => { if (!e.relatedTarget) zone.classList.remove("over"); }));
    document.addEventListener("drop", (e) => {
      zone.classList.remove("over");
      if (!hasFiles(e)) return;
      e.preventDefault();
      if (typeof window.CardisHandoff.fromDataTransfer === "function") {
        window.CardisHandoff.fromDataTransfer(e.dataTransfer).then(send);
      } else {
        send(e.dataTransfer.files);
      }
    });
  }

  // On phones a button to open the viewer stays at the bottom once the hero's own buttons scroll away.
  const cta = document.getElementById("float-cta"), hero = document.querySelector(".portal-hero");
  if (cta && hero && "IntersectionObserver" in window) {
    const setAway = (away) => {
      if (away && document.activeElement === cta) {
        const target = hero.querySelector(".cta .btn.primary") || hero.querySelector("a, button");
        if (target) target.focus({ preventScroll: true });
        else cta.blur();
      }
      cta.classList.toggle("away", away);
      cta.inert = away;
    };
    setAway(true);
    new IntersectionObserver((entries) => setAway(entries[0].isIntersecting)).observe(hero);
  }

  // Floating bytes from the header every CATIA V5 file starts with (docs/format/header.md:
  // the magic "V5_CFV2", ff x 8 and zeros) are pulled toward the corners of a turning solid.
  const c = document.getElementById("field"), btn = document.getElementById("pause");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  if (c && btn) {
    const TOKENS = ["56", "35", "5F", "43", "46", "56", "32", "00", "FF", "FF", "00", "00"];
    const g = c.getContext("2d");
    let W = 0, H = 0, t = 0, mx = 0, my = 0, P = [], playing = !reduce.matches, visible = true, raf = 0;
    const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
    const V = [[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1], [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]];
    const E = [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7], [0, 2], [4, 6], [1, 6], [3, 4]];
    const size = () => {
      const d = Math.min(devicePixelRatio || 1, 2);
      W = c.clientWidth; H = c.clientHeight;
      c.width = W * d; c.height = H * d; g.setTransform(d, 0, 0, d, 0, 0);
      P = Array.from({ length: Math.round(W * H / 9000) }, (_, i) => ({ x: Math.random() * W, y: Math.random() * H, ch: TOKENS[i % TOKENS.length], k: Math.random() }));
    };
    const proj = (v, a, b, s) => {
      const [x, y, z] = v;
      const x1 = x * Math.cos(a) - z * Math.sin(a), z1 = x * Math.sin(a) + z * Math.cos(a);
      const y1 = y * Math.cos(b) - z1 * Math.sin(b), z2 = y * Math.sin(b) + z1 * Math.cos(b);
      const f = 4 / (4 + z2);
      return [W / 2 + x1 * s * f, H / 2 + y1 * s * f];
    };
    const frame = () => {
      const ink = css("--ink"), hot = css("--accent"), cool = css("--cool");
      const compact = innerWidth <= 720;
      g.clearRect(0, 0, W, H);
      const s = Math.min(W, H) * 0.22, a = t + mx * 0.6, b = 0.5 + my * 0.4;
      const pts = V.map((v) => proj(v, a, b, s));
      g.font = "12px ui-monospace, Menlo, monospace";
      P.forEach((p, i) => {
        if (playing) {
          const tgt = pts[i % 8], pull = (Math.sin(t * 2 + p.k * 6) + 1) / 2 * 0.012;
          p.x += (tgt[0] - p.x) * pull + (p.k - 0.5) * 0.4;
          p.y += (tgt[1] - p.y) * pull + 0.25;
          if (p.y > H) { p.y = -10; p.x = Math.random() * W; }
        }
        const hotByte = i % 9 === 0;
        g.globalAlpha = compact ? (hotByte ? 0.16 : 0.08) : (hotByte ? 0.55 : 0.16);
        g.fillStyle = hotByte ? hot : ink;
        g.fillText(p.ch, p.x, p.y);
      });
      g.lineWidth = compact ? 1.2 : 1.6;
      E.forEach(([i, j], k) => {
        g.globalAlpha = compact ? (k > 11 ? 0.12 : 0.2) : (k > 11 ? 0.45 : 0.9);
        g.strokeStyle = k > 11 ? cool : hot;
        g.beginPath(); g.moveTo(...pts[i]); g.lineTo(...pts[j]); g.stroke();
      });
      g.globalAlpha = 1;
    };
    const loop = () => { t += 0.006; frame(); raf = playing && visible ? requestAnimationFrame(loop) : 0; };
    const setPlaying = (on) => {
      playing = on;
      btn.textContent = on ? copy.pause : copy.play;
      btn.setAttribute("aria-pressed", String(!on));
      if (on && visible && !raf) raf = requestAnimationFrame(loop);
      if (!on) frame();
    };
    btn.addEventListener("click", () => setPlaying(!playing));
    addEventListener("pointermove", (e) => { mx = e.clientX / innerWidth - 0.5; my = e.clientY / innerHeight - 0.5; if (!playing) frame(); });
    new IntersectionObserver((entries) => { visible = entries[0].isIntersecting; if (visible && playing && !raf) raf = requestAnimationFrame(loop); }).observe(c);
    const ro = new ResizeObserver(() => { size(); frame(); });
    ro.observe(c);
    matchMedia("(prefers-color-scheme: light)").addEventListener("change", frame);
    document.addEventListener("cardis-theme", frame);
    size();
    setPlaying(playing);
  }

  // The demo video plays on its own only when motion is allowed and it is on screen; it has controls.
  const demo = document.getElementById("demo");
  if (demo && !reduce.matches) {
    new IntersectionObserver((entries) => { if (entries[0].isIntersecting) demo.play().catch(() => {}); else demo.pause(); }, { threshold: 0.4 }).observe(demo);
  }
})();
