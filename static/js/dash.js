/* CLRI dashboard library — theme-aware Chart.js builders, live KPIs (SSE with
   polling fallback), Leaflet heatmap, drill-down, timeline, PNG/CSV export.
   Every chart is fed by server-rendered JSON from the real database. */
(function () {
  "use strict";
  var D = window.CLRIDash = { charts: {}, builders: {}, std: {} };
  var CLRI = window.CLRI = window.CLRI || {};
  var reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); };
  function $(s, c) { return (c || document).querySelector(s); }
  function css(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }
  function hexA(hex, a) {
    var h = (hex || "#888").replace("#", ""); if (h.length === 3) h = h.replace(/(.)/g, "$1$1");
    var n = parseInt(h, 16); return "rgba(" + (n >> 16 & 255) + "," + (n >> 8 & 255) + "," + (n & 255) + "," + a + ")";
  }
  D.hexA = hexA;
  function theme() {
    var b = {}; (CLRI.bands || ["Low", "Medium", "High", "Critical"]).forEach(function (n) { b[n] = CLRI.band(n); });
    return { text: css("--text"), muted: css("--text-muted"), grid: css("--border"), gridStrong: css("--border-strong"),
      gold: css("--gold"), goldStrong: css("--gold-strong"), green: css("--green"), brick: css("--brick"), teal: css("--teal"),
      surface: css("--surface"), surface2: css("--surface-2"), glass: css("--glass-strong"), bands: b };
  }
  D.theme = theme;

  function defaults(T) {
    var C = Chart.defaults;
    C.color = T.muted; C.font.family = "IBM Plex Sans, sans-serif"; C.font.size = 11.5;
    C.animation.duration = reduce ? 0 : 900; C.animation.easing = "easeOutQuart";
    C.maintainAspectRatio = false; C.responsive = true;
    var tt = C.plugins.tooltip;
    tt.backgroundColor = T.surface2; tt.titleColor = T.text; tt.bodyColor = T.muted; tt.borderColor = T.gridStrong; tt.borderWidth = 1;
    tt.cornerRadius = 12; tt.padding = 12; tt.boxPadding = 5; tt.usePointStyle = true; tt.titleFont = { family: "IBM Plex Mono", size: 11, weight: "600" };
    tt.bodyFont = { family: "IBM Plex Sans", size: 12.5 };
    C.plugins.legend.labels.usePointStyle = true; C.plugins.legend.labels.boxWidth = 8; C.plugins.legend.labels.padding = 14;
    C.interaction = { mode: "nearest", intersect: true };
  }
  function scales(T, o) {
    o = o || {};
    var ax = function (grid) { return { grid: { color: grid ? T.grid : "transparent", drawTicks: false }, border: { display: false }, ticks: { padding: 8 } }; };
    return { x: Object.assign(ax(o.xGrid), o.x || {}), y: Object.assign(ax(o.yGrid !== false), o.y || {}) };
  }
  function grad(ctx, color, a0, a1) {
    var h = ctx.canvas.clientHeight || 260, g = ctx.createLinearGradient(0, 0, 0, h);
    g.addColorStop(0, hexA(color, a0)); g.addColorStop(1, hexA(color, a1)); return g;
  }

  /* ---------- registry: build, rebuild on theme change, empty states ---------- */
  D.add = function (id, builder) { D.builders[id] = builder; };
  function holder(id) { var c = document.getElementById(id); return c && c.closest(".px-chart"); }
  function build(id) {
    var canvas = document.getElementById(id), h = holder(id);
    if (!canvas) return;
    if (D.charts[id]) { D.charts[id].destroy(); delete D.charts[id]; }
    var cfg = null;
    try { cfg = D.builders[id](theme(), canvas.getContext("2d")); } catch (e) { console.error("chart " + id, e); }
    if (h) { h.classList.remove("is-loading"); h.classList.toggle("is-empty", !cfg); }
    if (cfg) D.charts[id] = new Chart(canvas, cfg);
  }
  D.renderAll = function () {
    if (typeof Chart === "undefined") {
      document.querySelectorAll(".px-chart").forEach(function (h) {
        h.classList.remove("is-loading");
        h.innerHTML = '<div class="px-empty" style="display:grid">Charts could not load — check your connection and <a href="" onclick="location.reload();return false">retry</a>.</div>';
      }); return;
    }
    defaults(theme());
    Object.keys(D.builders).forEach(function (id) {
      // build charts as they approach the viewport so first paint stays fast
      var h = holder(id);
      if (!("IntersectionObserver" in window) || !h) return build(id);
      var io = new IntersectionObserver(function (en) { if (en[0].isIntersecting) { io.disconnect(); build(id); } }, { rootMargin: "240px" });
      io.observe(h);
    });
  };
  var rebuildT;
  new MutationObserver(function () {
    clearTimeout(rebuildT);
    rebuildT = setTimeout(function () {
      if (typeof Chart === "undefined") return; defaults(theme());
      Object.keys(D.charts).forEach(build);
      if (D._mapTheme) D._mapTheme();
    }, 60);
  }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-palette"] });

  /* ---------- sparkline (tiny canvas, no Chart.js) ---------- */
  D.spark = function (canvas, vals, color) {
    if (!canvas || !vals || vals.length < 2) { if (canvas) canvas.remove(); return; }
    var dpr = window.devicePixelRatio || 1, w = canvas.clientWidth || 86, h = canvas.clientHeight || 34;
    canvas.width = w * dpr; canvas.height = h * dpr;
    var c = canvas.getContext("2d"); c.scale(dpr, dpr);
    var min = Math.min.apply(null, vals), max = Math.max.apply(null, vals), rng = max - min || 1;
    var pts = vals.map(function (v, i) { return [i / (vals.length - 1) * (w - 4) + 2, h - 4 - (v - min) / rng * (h - 8)]; });
    var g = c.createLinearGradient(0, 0, 0, h); g.addColorStop(0, hexA(color, .35)); g.addColorStop(1, hexA(color, 0));
    c.beginPath(); pts.forEach(function (p, i) { i ? c.lineTo(p[0], p[1]) : c.moveTo(p[0], p[1]); });
    c.strokeStyle = color; c.lineWidth = 2; c.lineJoin = "round"; c.stroke();
    c.lineTo(w - 2, h); c.lineTo(2, h); c.closePath(); c.fillStyle = g; c.fill();
  };

  /* ---------- standard chart builders (take real data, return Chart config) ---------- */
  var S = D.std;
  var sum = function (a) { return a.reduce(function (x, y) { return x + (y || 0); }, 0); };

  S.riskDonut = function (counts, onClick) {
    return function (T) {
      var labels = Object.keys(counts), total = sum(Object.values(counts)); if (!total) return null;
      return { type: "doughnut",
        plugins: [{ id: "center", beforeDraw: function (ch) {
          var m = ch.getDatasetMeta(0); if (!m.data.length) return; var c = ch.ctx, x = m.data[0].x, y = m.data[0].y;
          c.save(); c.textAlign = "center"; c.textBaseline = "middle"; c.fillStyle = T.text; c.font = "700 30px Fraunces, serif"; c.fillText(total.toLocaleString(), x, y - 8);
          c.fillStyle = T.muted; c.font = "600 10px IBM Plex Mono, monospace"; c.fillText("CHILDREN SCORED", x, y + 17); c.restore(); } }],
        data: { labels: labels, datasets: [{ data: labels.map(function (l) { return counts[l]; }), backgroundColor: labels.map(function (l) { return T.bands[l]; }),
          borderColor: "transparent", borderWidth: 0, spacing: 4, borderRadius: 9, hoverOffset: 10 }] },
        options: { cutout: "74%", layout: { padding: 8 }, plugins: { legend: { display: false },
          tooltip: { callbacks: { label: function (c) { return " " + c.label + ": " + c.parsed.toLocaleString() + " (" + (c.parsed / total * 100).toFixed(1) + "%)"; } } } },
          onClick: function (e, els) { if (els.length && onClick) onClick(labels[els[0].index]); },
          onHover: function (e, els) { e.native.target.style.cursor = els.length && onClick ? "pointer" : "default"; } } };
    };
  };

  S.riskTrend = function (d) {
    return function (T, ctx) {
      if (!d || !d.labels || !d.labels.length) return null;
      return { type: "line", data: { labels: d.labels, datasets: [
        { label: "Avg risk score", data: d.avg, yAxisID: "y", borderColor: T.gold, backgroundColor: grad(ctx, T.gold, .38, 0), fill: true, tension: .4, borderWidth: 3, pointRadius: 3.5, pointHoverRadius: 7, pointBackgroundColor: T.surface, pointBorderColor: T.gold, pointBorderWidth: 2 },
        { label: "High + Critical scored", data: d.high, yAxisID: "y1", type: "bar", backgroundColor: hexA(T.brick, .55), hoverBackgroundColor: T.brick, borderRadius: 7, maxBarThickness: 26 }] },
        options: { interaction: { mode: "index", intersect: false }, plugins: { legend: { position: "bottom" } },
          scales: Object.assign(scales(T), { y: { position: "left", min: 0, max: 100, title: { display: true, text: "Avg score" }, grid: { color: T.grid }, border: { display: false } },
            y1: { position: "right", beginAtZero: true, grid: { display: false }, border: { display: false }, title: { display: true, text: "Children" } } }) } };
    };
  };

  S.areaMix = function (d, onClick) {
    return function (T) {
      if (!d || !d.labels || !d.labels.length) return null;
      var names = Object.keys(d.series);
      return { type: "bar", data: { labels: d.labels, datasets: names.map(function (b) { return { label: b, data: d.series[b], backgroundColor: T.bands[b], borderRadius: 5, borderSkipped: false, maxBarThickness: 30 }; }) },
        options: { indexAxis: "y", interaction: { mode: "index", intersect: false }, plugins: { legend: { position: "bottom" } },
          scales: { x: { stacked: true, grid: { color: T.grid }, border: { display: false }, title: { display: true, text: "Children" } }, y: { stacked: true, grid: { display: false }, border: { display: false } } },
          onClick: function (e, els) { if (els.length && onClick) onClick(d.labels[els[0].index], d.kind); },
          onHover: function (e, els) { e.native.target.style.cursor = els.length && onClick ? "pointer" : "default"; } } };
    };
  };

  S.factors = function (d) {
    return function (T) {
      if (!d || !d.labels || !d.labels.length) return null;
      return { type: "bar", data: { labels: d.labels, datasets: [
        { label: "Factor present", data: d.with, backgroundColor: T.brick, borderRadius: 6, maxBarThickness: 16 },
        { label: "Factor absent", data: d.without, backgroundColor: hexA(T.teal, .75), borderRadius: 6, maxBarThickness: 16 }] },
        options: { indexAxis: "y", interaction: { mode: "index", intersect: false }, plugins: { legend: { position: "bottom" },
          tooltip: { callbacks: { afterBody: function (it) { return "Children with factor: " + (d.n[it[0].dataIndex] || 0).toLocaleString(); } } } },
          scales: { x: { min: 0, max: 100, grid: { color: T.grid }, border: { display: false }, title: { display: true, text: "Average risk score" } }, y: { grid: { display: false }, border: { display: false } } } } };
    };
  };

  S.attendance = function (d) {
    return function (T) {
      if (!d || !d.labels || !sum(d.count)) return null;
      var cols = [T.bands.Critical, T.bands.High, T.bands.Medium, T.bands.Low];
      return { type: "bar", data: { labels: d.labels, datasets: [
        { label: "Avg risk score", data: d.risk, backgroundColor: cols, borderRadius: 10, maxBarThickness: 54, yAxisID: "y" },
        { label: "Children", data: d.count, type: "line", borderColor: T.goldStrong, backgroundColor: T.goldStrong, pointRadius: 4, pointHoverRadius: 7, tension: .35, borderWidth: 2.5, yAxisID: "y1" }] },
        options: { interaction: { mode: "index", intersect: false }, plugins: { legend: { position: "bottom" } },
          scales: { x: { grid: { display: false }, border: { display: false }, title: { display: true, text: "School attendance" } },
            y: { min: 0, max: 100, grid: { color: T.grid }, border: { display: false }, title: { display: true, text: "Avg risk" } },
            y1: { position: "right", beginAtZero: true, grid: { display: false }, border: { display: false } } } } };
    };
  };

  S.scatter = function (d, childUrl) {
    return function (T) {
      if (!d) return null; var any = false;
      var ds = Object.keys(d).map(function (b) { if (d[b].length) any = true; return { label: b, data: d[b], backgroundColor: hexA(T.bands[b], .62), borderColor: T.bands[b], pointRadius: 4.2, pointHoverRadius: 8, borderWidth: 1 }; });
      if (!any) return null;
      return { type: "scatter", data: { datasets: ds }, options: { plugins: { legend: { position: "bottom" },
        tooltip: { callbacks: { title: function (it) { return it[0].raw.id; }, label: function (c) { return " ₹" + c.raw.x.toLocaleString() + " / month · risk " + c.raw.y; } } } },
        scales: { x: { type: "linear", grid: { color: T.grid }, border: { display: false }, title: { display: true, text: "Monthly household income (₹)" }, ticks: { callback: function (v) { return v >= 1000 ? v / 1000 + "k" : v; } } },
          y: { min: 0, max: 100, grid: { color: T.grid }, border: { display: false }, title: { display: true, text: "Risk score" } } },
        onClick: function (e, els, ch) { if (els.length) { var p = ch.data.datasets[els[0].datasetIndex].data[els[0].index]; location.href = childUrl + "/" + encodeURIComponent(p.id); } },
        onHover: function (e, els) { e.native.target.style.cursor = els.length ? "pointer" : "default"; } } };
    };
  };

  S.ageBand = function (d) {
    return function (T) {
      if (!d || !d.series) return null; var tot = 0; Object.keys(d.series).forEach(function (k) { tot += sum(d.series[k]); }); if (!tot) return null;
      return { type: "bar", data: { labels: d.labels, datasets: Object.keys(d.series).map(function (b) { return { label: b, data: d.series[b], backgroundColor: T.bands[b], borderRadius: 6, borderSkipped: false, maxBarThickness: 56 }; }) },
        options: { interaction: { mode: "index", intersect: false }, plugins: { legend: { position: "bottom" } },
          scales: { x: { stacked: true, grid: { display: false }, border: { display: false }, title: { display: true, text: "Age group" } }, y: { stacked: true, grid: { color: T.grid }, border: { display: false } } } } };
    };
  };

  S.ageGender = function (d) {
    return function (T) {
      if (!d || !d.genders || !Object.keys(d.genders).length) return null;
      var pal = [T.gold, T.teal, T.brick, T.green], i = 0;
      return { type: "bar", data: { labels: d.labels, datasets: Object.keys(d.genders).map(function (g) { var c = pal[i++ % pal.length]; return { label: g, data: d.genders[g].risk, backgroundColor: c, borderRadius: 7, maxBarThickness: 34, _n: d.genders[g].count }; }) },
        options: { interaction: { mode: "index", intersect: false }, plugins: { legend: { position: "bottom" },
          tooltip: { callbacks: { label: function (c) { return " " + c.dataset.label + ": avg risk " + c.parsed.y + " · " + (c.dataset._n[c.dataIndex] || 0).toLocaleString() + " children"; } } } },
          scales: { x: { grid: { display: false }, border: { display: false } }, y: { min: 0, max: 100, grid: { color: T.grid }, border: { display: false }, title: { display: true, text: "Avg risk score" } } } } };
    };
  };

  S.genderBars = function (d) {
    return function (T) {
      if (!d || !d.labels || !d.labels.length) return null;
      return { type: "bar", data: { labels: d.labels, datasets: [
        { label: "Avg attendance %", data: d.attendance, backgroundColor: T.teal, borderRadius: 8, maxBarThickness: 40 },
        { label: "Avg risk score", data: d.risk, backgroundColor: T.brick, borderRadius: 8, maxBarThickness: 40 }] },
        options: { interaction: { mode: "index", intersect: false }, plugins: { legend: { position: "bottom" } }, scales: { x: { grid: { display: false }, border: { display: false } }, y: { beginAtZero: true, max: 100, grid: { color: T.grid }, border: { display: false } } } } };
    };
  };

  S.hbar = function (labels, values, tone, label) {
    return function (T) {
      if (!labels || !labels.length || !sum(values)) return null;
      return { type: "bar", data: { labels: labels, datasets: [{ label: label || "Count", data: values, backgroundColor: T[tone] || tone, borderRadius: 8, maxBarThickness: 22 }] },
        options: { indexAxis: "y", plugins: { legend: { display: false } }, scales: { x: { grid: { color: T.grid }, border: { display: false } }, y: { grid: { display: false }, border: { display: false } } } } };
    };
  };

  S.vbar = function (labels, values, colorFn, label) {
    return function (T) {
      if (!labels || !labels.length || !sum(values)) return null;
      return { type: "bar", data: { labels: labels, datasets: [{ label: label || "Count", data: values, backgroundColor: labels.map(function (l, i) { return colorFn(T, l, i); }), borderRadius: 10, maxBarThickness: 48 }] },
        options: { plugins: { legend: { display: false } }, scales: { x: { grid: { display: false }, border: { display: false } }, y: { beginAtZero: true, grid: { color: T.grid }, border: { display: false }, ticks: { precision: 0 } } } } };
    };
  };

  S.donut = function (labels, values, colorFn, centerLabel) {
    return function (T) {
      var total = sum(values); if (!labels || !total) return null;
      return { type: "doughnut",
        plugins: [{ id: "c2", beforeDraw: function (ch) { var m = ch.getDatasetMeta(0); if (!m.data.length) return; var c = ch.ctx;
          c.save(); c.textAlign = "center"; c.textBaseline = "middle"; c.fillStyle = T.text; c.font = "700 26px Fraunces, serif"; c.fillText(total.toLocaleString(), m.data[0].x, m.data[0].y - 6);
          c.fillStyle = T.muted; c.font = "600 9.5px IBM Plex Mono, monospace"; c.fillText((centerLabel || "TOTAL").toUpperCase(), m.data[0].x, m.data[0].y + 15); c.restore(); } }],
        data: { labels: labels, datasets: [{ data: values, backgroundColor: labels.map(function (l, i) { return colorFn(T, l, i); }), borderWidth: 0, spacing: 3, borderRadius: 7, hoverOffset: 8 }] },
        options: { cutout: "70%", layout: { padding: 6 }, plugins: { legend: { position: "bottom" } } } };
    };
  };

  S.line = function (labels, values, label, tone) {
    return function (T, ctx) {
      if (!labels || !labels.length) return null; var c = T[tone || "gold"];
      return { type: "line", data: { labels: labels, datasets: [{ label: label, data: values, borderColor: c, backgroundColor: grad(ctx, c, .35, 0), fill: true, tension: .4, borderWidth: 3, pointRadius: 3.5, pointHoverRadius: 7, pointBackgroundColor: T.surface, pointBorderColor: c, pointBorderWidth: 2 }] },
        options: { interaction: { mode: "index", intersect: false }, plugins: { legend: { display: false } }, scales: { x: { grid: { display: false }, border: { display: false } }, y: { beginAtZero: true, grid: { color: T.grid }, border: { display: false }, ticks: { precision: 0 } } } } };
    };
  };

  S.models = function (d) {
    return function (T) {
      if (!d || !d.models || !d.models.length) return null;
      var m = d.models;
      return { type: "bar", data: { labels: m.map(function (x) { return x.name; }), datasets: [
        { label: "ROC-AUC", data: m.map(function (x) { return x.auc; }), backgroundColor: T.gold, borderRadius: 5, maxBarThickness: 12 },
        { label: "F1", data: m.map(function (x) { return x.f1; }), backgroundColor: T.teal, borderRadius: 5, maxBarThickness: 12 },
        { label: "Accuracy", data: m.map(function (x) { return x.accuracy; }), backgroundColor: hexA(T.text, .55), borderRadius: 5, maxBarThickness: 12 }] },
        options: { indexAxis: "y", interaction: { mode: "index", intersect: false }, plugins: { legend: { position: "bottom" }, tooltip: { callbacks: { label: function (c) { return " " + c.dataset.label + ": " + (+c.parsed.x).toFixed(3); } } } },
          scales: { x: { min: 0, max: 1, grid: { color: T.grid }, border: { display: false } }, y: { grid: { display: false }, border: { display: false } } } } };
    };
  };

  S.roc = function (d) {
    return function (T) {
      if (!d || !d.roc || !Object.keys(d.roc).length) return null;
      var pal = [T.gold, T.teal, T.brick, T.green], i = 0;
      var ds = Object.keys(d.roc).map(function (n) {
        var r = d.roc[n], isBest = n === d.best, c = isBest ? T.gold : pal[(++i) % pal.length];
        return { label: n + (isBest ? " (best)" : ""), data: r.fpr.map(function (x, k) { return { x: x, y: r.tpr[k] }; }), borderColor: c, backgroundColor: hexA(c, .12), fill: isBest, borderWidth: isBest ? 3.5 : 1.8, pointRadius: 0, pointHoverRadius: 5, tension: .25, showLine: true, order: isBest ? 0 : 1 };
      });
      ds.push({ label: "Chance", data: [{ x: 0, y: 0 }, { x: 1, y: 1 }], borderColor: hexA(T.muted, .6), borderDash: [6, 6], borderWidth: 1.5, pointRadius: 0, showLine: true });
      return { type: "scatter", data: { datasets: ds }, options: { interaction: { mode: "nearest", intersect: false }, plugins: { legend: { position: "bottom" },
        tooltip: { callbacks: { label: function (c) { return " " + c.dataset.label + ": FPR " + c.parsed.x.toFixed(2) + ", TPR " + c.parsed.y.toFixed(2); } } } },
        scales: { x: { min: 0, max: 1, grid: { color: T.grid }, border: { display: false }, title: { display: true, text: "False-positive rate" } }, y: { min: 0, max: 1, grid: { color: T.grid }, border: { display: false }, title: { display: true, text: "True-positive rate" } } } } };
    };
  };

  /* confusion matrix: plain HTML grid (clearer than a chart) */
  D.confusion = function (el, cm) {
    if (!el || !cm) return;
    var tot = cm[0][0] + cm[0][1] + cm[1][0] + cm[1][1], cells = [["True negative", cm[0][0], "green"], ["False positive", cm[0][1], "gold"], ["False negative", cm[1][0], "brick"], ["True positive", cm[1][1], "teal"]];
    el.innerHTML = '<div style="display:grid;grid-template-columns:auto 1fr 1fr;gap:8px;align-items:stretch;font-size:12px">' +
      '<span></span><b style="text-align:center;color:var(--text-muted);font:600 10.5px var(--font-mono);letter-spacing:.1em">PRED: NOT AT RISK</b><b style="text-align:center;color:var(--text-muted);font:600 10.5px var(--font-mono);letter-spacing:.1em">PRED: AT RISK</b>' +
      '<b style="writing-mode:vertical-rl;transform:rotate(180deg);text-align:center;color:var(--text-muted);font:600 10.5px var(--font-mono);letter-spacing:.1em">ACTUAL: NOT</b>' + [0, 1].map(function (i) { return cellHtml(cells[i], tot); }).join("") +
      '<b style="writing-mode:vertical-rl;transform:rotate(180deg);text-align:center;color:var(--text-muted);font:600 10.5px var(--font-mono);letter-spacing:.1em">ACTUAL: AT RISK</b>' + [2, 3].map(function (i) { return cellHtml(cells[i], tot); }).join("") + "</div>";
    function cellHtml(c, t) { return '<div style="padding:16px 10px;border-radius:14px;text-align:center;background:color-mix(in srgb,var(--' + c[2] + ') ' + (12 + Math.round(c[1] / t * 70)) + '%,transparent);border:1px solid color-mix(in srgb,var(--' + c[2] + ') 40%,transparent)"><div style="font:700 24px var(--font-display)">' + c[1].toLocaleString() + '</div><div style="color:var(--text-muted)">' + c[0] + " · " + (c[1] / t * 100).toFixed(1) + "%</div></div>"; }
  };

  /* ranked list with bars — click opens drill-down */
  D.rank = function (el, items, onClick) {
    if (!el) return;
    if (!items || !items.length) { el.innerHTML = '<div class="px-empty" style="display:grid;position:static;padding:30px">No data in your scope yet.</div>'; return; }
    var T = theme();
    el.innerHTML = items.map(function (r, i) {
      var col = T.bands[r.band || (r.avg <= 30 ? "Low" : r.avg <= 60 ? "Medium" : r.avg <= 80 ? "High" : "Critical")];
      return '<button type="button" class="px-rank-row" data-i="' + i + '" title="Drill into ' + esc(r.name) + '"><span class="nm">' + esc(r.name) + '</span><span class="bar"><i style="background:' + col + '" data-w="' + Math.min(100, r.avg) + '"></i></span><b>' + r.avg + "</b></button>";
    }).join("");
    requestAnimationFrame(function () { setTimeout(function () { el.querySelectorAll(".bar i").forEach(function (b) { b.style.width = b.getAttribute("data-w") + "%"; }); }, 60); });
    el.onclick = function (e) { var b = e.target.closest(".px-rank-row"); if (b && onClick) onClick(items[+b.dataset.i]); };
  };

  /* ---------- export: PNG / CSV for any chart ---------- */
  function download(name, href) { var a = document.createElement("a"); a.href = href; a.download = name; document.body.appendChild(a); a.click(); a.remove(); }
  var stamp = function () { return new Date().toISOString().slice(0, 10); };
  D.exportPng = function (id) {
    var ch = D.charts[id]; if (!ch) return;
    var src = ch.canvas, pad = 28, head = 56, c = document.createElement("canvas"); c.width = src.width + pad * 2; c.height = src.height + head + pad;
    var x = c.getContext("2d"), T = theme(), card = src.closest(".px-card"), title = card ? (card.querySelector("h3") || {}).textContent : id;
    x.fillStyle = T.surface; x.fillRect(0, 0, c.width, c.height);
    x.fillStyle = T.goldStrong; x.font = "700 18px Fraunces, serif"; x.fillText("CLRI", pad, 34);
    x.fillStyle = T.text; x.font = "600 15px IBM Plex Sans, sans-serif"; x.fillText((title || "").trim(), pad + 62, 34);
    x.fillStyle = T.muted; x.font = "11px IBM Plex Mono, monospace"; x.textAlign = "right"; x.fillText(stamp(), c.width - pad, 34); x.textAlign = "left";
    x.drawImage(src, pad, head); download("clri-" + id + "-" + stamp() + ".png", c.toDataURL("image/png"));
    if (window.showToast) showToast("Chart image downloaded", "success");
  };
  D.exportCsv = function (id) {
    var ch = D.charts[id]; if (!ch) return; var d = ch.data, rows = [];
    if (ch.config.type === "scatter" || (d.datasets[0] && d.datasets[0].data[0] && typeof d.datasets[0].data[0] === "object")) {
      rows.push(["series", "x", "y", "id"]); d.datasets.forEach(function (s) { s.data.forEach(function (p) { rows.push([s.label, p.x, p.y, p.id || ""]); }); });
    } else {
      rows.push(["label"].concat(d.datasets.map(function (s) { return s.label; }))); d.labels.forEach(function (l, i) { rows.push([l].concat(d.datasets.map(function (s) { return s.data[i]; }))); });
    }
    var csv = rows.map(function (r) { return r.map(function (v) { v = v == null ? "" : String(v); return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; }).join(","); }).join("\n");
    download("clri-" + id + "-" + stamp() + ".csv", "data:text/csv;charset=utf-8," + encodeURIComponent(csv));
    if (window.showToast) showToast("Chart data exported as CSV", "success");
  };
  document.addEventListener("click", function (e) {
    var p = e.target.closest("[data-png]"), c = e.target.closest("[data-csv]"), pr = e.target.closest("[data-print]");
    if (p) D.exportPng(p.getAttribute("data-png")); if (c) D.exportCsv(c.getAttribute("data-csv"));
    if (pr) { D.renderAll && Object.keys(D.charts).length; window.print(); }
  });

  /* ---------- live KPI updates (SSE, polling fallback) ---------- */
  D.live = function () {
    var pill = $("#px-live"), label = $("#px-live-state"), stampEl = $("#px-updated"), last = {}, lastAlert = null, first = true, es, pollT;
    function state(on, text) { if (pill) pill.classList.toggle("off", !on); if (label) label.textContent = text; }
    function apply(s) {
      ["total_children", "alert_open", "cases_open", "complaints_new"].forEach(function (k) {
        var el = document.querySelector('[data-live="' + k + '"]'); if (!el || s[k] == null) return;
        if (last[k] !== s[k]) { CLRI.countTo(el, s[k], 0); if (last[k] != null) { var card = el.closest(".px-kpi"); if (card) { card.classList.remove("flash"); void card.offsetWidth; card.classList.add("flash"); } } last[k] = s[k]; }
      });
      if (stampEl && s.updated_at) stampEl.textContent = s.updated_at;
      if (s.latest_alert) { if (!first && lastAlert !== null && s.latest_alert.id !== lastAlert && window.showToast) showToast(s.latest_alert.severity + " alert · " + s.latest_alert.child_id + ": " + s.latest_alert.message, "error"); lastAlert = s.latest_alert.id; }
      first = false;
    }
    function poll() { fetch("/api/dashboard/live", { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (s) { apply(s); state(true, "Live · polling"); }).catch(function () { state(false, "Offline"); }); }
    function startPoll() { if (pollT) return; poll(); pollT = setInterval(poll, 20000); }
    if (!window.EventSource) { startPoll(); return; }
    function open() {
      es = new EventSource("/api/stream"); state(false, "Connecting…");
      es.addEventListener("snapshot", function (e) { try { apply(JSON.parse(e.data)); state(true, "Live"); } catch (x) {} });
      es.onopen = function () { state(true, "Live"); };
      es.onerror = function () { state(false, "Reconnecting…"); if (es.readyState === 2) { es.close(); startPoll(); } };
    }
    open();
  };

  /* ---------- timeline ---------- */
  var KIND = { Critical: "var(--band-critical)", High: "var(--band-high)", Medium: "var(--band-medium)", Low: "var(--band-low)", info: "var(--teal)" };
  D.timeline = function (id) {
    var el = document.getElementById(id); if (!el) return;
    function load() {
      fetch("/api/timeline", { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (d) {
        var items = d.items || [];
        el.innerHTML = items.length ? items.map(function (i, k) {
          var inner = "<b>" + esc(i.title) + "</b><p>" + esc(i.detail) + "</p><time>" + esc(CLRI.relTime(i.time)) + "</time>";
          return '<li class="px-tl-item" style="--c:' + (KIND[i.severity] || KIND.info) + ';animation-delay:' + Math.min(k * 40, 400) + 'ms"><span class="px-tl-dot"></span><div class="px-tl-body">' + (i.url ? '<a href="' + esc(i.url) + '">' + inner + "</a>" : inner) + "</div></li>";
        }).join("") : '<li class="px-notif-empty">No recent activity yet.</li>';
      }).catch(function () { el.innerHTML = '<li class="px-notif-empty">Timeline unavailable right now.</li>'; });
    }
    load(); setInterval(function () { if (!document.hidden) load(); }, 45000);
  };

  /* ---------- drill-down modal ---------- */
  D.drill = function (district, village) {
    var body = CLRI.modal.open('<div style="display:grid;place-items:center;height:200px"><div class="px-spinner"></div></div>', { label: "Drill-down: " + district });
    fetch("/api/dashboard/drill?district=" + encodeURIComponent(district) + (village ? "&village=" + encodeURIComponent(village) : ""), { credentials: "same-origin" })
      .then(function (r) { return r.json(); }).then(function (d) {
        if (!d.ok) { body.innerHTML = '<div class="px-empty" style="display:grid;position:static">' + esc(d.error || "Not available") + "</div>"; return; }
        var T = theme(), tot = d.total || 1;
        var stack = Object.keys(d.bands).map(function (b) { return '<i title="' + b + ": " + d.bands[b] + '" style="flex:' + (d.bands[b] || 0.0001) + ";background:" + T.bands[b] + '"></i>'; }).join("");
        var legend = Object.keys(d.bands).map(function (b) { return '<span><i style="background:' + T.bands[b] + '"></i>' + b + " <b>" + d.bands[b].toLocaleString() + "</b> (" + (d.bands[b] / tot * 100).toFixed(0) + "%)</span>"; }).join("");
        var vill = !village && d.villages.length ? '<h4 class="px-section-title" style="margin-top:22px">Villages · click to drill further</h4><div class="px-rank" id="drill-v"></div>' : "";
        var top = d.top.length ? '<h4 class="px-section-title" style="margin-top:22px">Highest-risk children</h4><table class="px-table"><thead><tr><th>Child</th><th>Age</th><th>Village</th><th>Risk</th></tr></thead><tbody>' + d.top.map(function (c) {
          return '<tr><td><a href="' + esc(c.url) + '">' + esc(c.id) + "</a></td><td>" + c.age + " · " + esc(c.gender) + "</td><td>" + esc(c.village) + '</td><td><span class="px-pill" style="--c:' + T.bands[c.band] + '">' + c.band + " " + c.score + "</span></td></tr>"; }).join("") + "</tbody></table>" : "";
        body.innerHTML = '<div class="px-drill-head"><div><div class="px-crumb">' + (village ? esc(district) + " › village" : "District drill-down") + "</div><h3>" + esc(village || district) + '</h3></div><a class="btn btn-primary" style="text-decoration:none;white-space:nowrap" href="' + esc(d.children_url) + '">Open records →</a></div>' +
          '<div class="px-statrow"><div><b>' + d.total.toLocaleString() + "</b><span>Children</span></div><div><b>" + d.avg + "</b><span>Avg risk score</span></div><div><b>" + (d.attendance == null ? "—" : d.attendance + "%") + "</b><span>Avg attendance</span></div><div><b>" + d.complaints_open + " / " + d.complaints + "</b><span>Complaints open / all</span></div></div>" +
          '<div style="display:flex;height:14px;border-radius:9px;overflow:hidden;gap:3px;margin:18px 0 10px">' + stack + '</div><div class="px-legend">' + legend + "</div>" + vill + top;
        if (!village) D.rank(body.querySelector("#drill-v"), d.villages.map(function (v) { return { name: v.village, avg: v.avg, count: v.count }; }), function (r) { D.drill(district, r.name); });
      }).catch(function () { body.innerHTML = '<div class="px-empty" style="display:grid;position:static">Could not load drill-down.</div>'; });
  };

  /* ---------- Leaflet risk heatmap ---------- */
  D.map = function (id, opts) {
    var el = document.getElementById(id); if (!el || typeof L === "undefined") return;
    var map = L.map(el, { preferCanvas: true, scrollWheelZoom: false, attributionControl: true }).setView([17.9, 79], 7);
    el.addEventListener("focusin", function () { map.scrollWheelZoom.enable(); }); el.addEventListener("mouseleave", function () { map.scrollWheelZoom.disable(); });
    var tile = null;
    function setTiles() {
      if (tile) map.removeLayer(tile);
      var dark = document.documentElement.getAttribute("data-theme") !== "light";
      tile = L.tileLayer("https://{s}.basemaps.cartocdn.com/" + (dark ? "dark_all" : "light_all") + "/{z}/{x}/{y}{r}.png", { attribution: "&copy; OpenStreetMap &copy; CARTO", maxZoom: 18, subdomains: "abcd" }).addTo(map);
      tile.bringToBack();
    }
    setTiles();
    var data = null, layer = null, mode = "heat", loading = el.querySelector(".px-map-loading");
    var band = function (avg) { return avg <= 30 ? "Low" : avg <= 60 ? "Medium" : avg <= 80 ? "High" : "Critical"; };
    function draw() {
      if (!data) return; if (layer) map.removeLayer(layer); var T = theme();
      if (mode === "heat") {
        layer = L.heatLayer(data.points.map(function (p) { return [p[1], p[2], Math.max(.12, p[3] / 100)]; }), { radius: 17, blur: 22, maxZoom: 11, minOpacity: .35, gradient: { .2: T.bands.Low, .5: T.bands.Medium, .75: T.bands.High, 1: T.bands.Critical } });
      } else {
        var src = mode === "villages" ? data.villages : data.districts; layer = L.layerGroup();
        src.forEach(function (d) {
          if (d.lat == null) return; var c = T.bands[band(d.avg)], r = Math.min(36, 9 + Math.sqrt(d.count) * (mode === "villages" ? 1.6 : .8));
          var m = L.circleMarker([d.lat, d.lng], { radius: r, color: c, fillColor: c, fillOpacity: .38, weight: 2 }).addTo(layer);
          m.bindTooltip("<b>" + esc(d.name) + "</b><br>" + d.count.toLocaleString() + " children · avg risk " + d.avg + "<br>" + d.high + " High/Critical<br><i>Click to drill down</i>", { direction: "top" });
          m.on("click", function () { if (mode === "villages") { var dn = (data.points.find(function (p) { return p[5] === d.name; }) || [])[6]; if (dn) D.drill(dn, d.name); } else D.drill(d.name); });
        });
      }
      layer.addTo(map);
    }
    D._mapTheme = function () { setTiles(); draw(); };
    var url = "/api/dashboard/geo" + (opts && opts.district ? "?district=" + encodeURIComponent(opts.district) : "");
    fetch(url, { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (d) {
      data = d; if (d.points.length) { map.fitBounds(L.latLngBounds(d.points.map(function (p) { return [p[1], p[2]]; })), { padding: [28, 28] }); }
      var cnt = document.getElementById(id + "-count"); if (cnt) cnt.textContent = d.points.length.toLocaleString() + " geo-located children";
      var vb = document.querySelector('[data-map-mode="villages"]'); if (vb && !d.villages.length) vb.hidden = true;
      draw(); if (loading) loading.classList.add("done");
      if (!d.points.length) { var n = document.createElement("div"); n.className = "px-empty"; n.style.cssText = "display:grid;z-index:700;pointer-events:none"; n.textContent = "No geo-located records in this area yet."; el.appendChild(n); }
    }).catch(function () { if (loading) loading.innerHTML = '<div class="px-empty" style="display:grid;position:static">Map data could not be loaded.</div>'; });
    document.querySelectorAll('[data-map-mode]').forEach(function (b) { b.addEventListener("click", function () {
      mode = b.getAttribute("data-map-mode"); document.querySelectorAll('[data-map-mode]').forEach(function (x) { x.setAttribute("aria-pressed", String(x === b)); }); draw(); }); });
    setTimeout(function () { map.invalidateSize(); }, 400);
  };

  D.boot = function () { D.renderAll(); D.live(); };
})();
