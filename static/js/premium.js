/* CLRI premium shell: mobile drawer, notification panel, KPI tilt,
   count-up numbers, modal helper, menus. Loaded deferred on every page. */
(function () {
  "use strict";
  var root = document.documentElement;
  function $(s, c) { return (c || document).querySelector(s); }
  function $$(s, c) { return Array.prototype.slice.call((c || document).querySelectorAll(s)); }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  var reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  var fine = window.matchMedia && matchMedia("(hover: hover) and (pointer: fine)").matches;
  window.CLRI = window.CLRI || {};
  window.CLRI.esc = esc;

  /* ---------- Mobile navigation drawer ---------- */
  var menuBtn = $("#px-menu-btn");
  function drawer(open) {
    root.classList.toggle("px-drawer", open);
    if (menuBtn) menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
  }
  if (menuBtn) {
    menuBtn.addEventListener("click", function (e) { e.stopPropagation(); drawer(!root.classList.contains("px-drawer")); });
    document.addEventListener("click", function (e) {
      if (root.classList.contains("px-drawer") && !e.target.closest("#app-sidebar")) drawer(false);
    });
    $$("#app-sidebar a").forEach(function (a) { a.addEventListener("click", function () { drawer(false); }); });
  }
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { drawer(false); closeNotif(); var m = $(".px-modal:not([hidden])"); if (m) CLRI.modal.close(); }
  });

  /* ---------- Count-up numbers ---------- */
  function fmt(n, dec) { return Number(n).toLocaleString(undefined, { minimumFractionDigits: dec, maximumFractionDigits: dec }); }
  window.CLRI.countTo = function (el, to, dec) {
    dec = dec == null ? (+el.getAttribute("data-dec") || 0) : dec;
    var from = parseFloat(el.getAttribute("data-cur") || "0") || 0;
    el.setAttribute("data-cur", to);
    if (reduce || from === to) { el.textContent = fmt(to, dec); return; }
    var t0 = null, dur = 900;
    (function step(ts) {
      if (t0 === null) t0 = ts;
      var p = Math.min(1, (ts - t0) / dur), e = 1 - Math.pow(1 - p, 3);
      el.textContent = fmt(from + (to - from) * e, dec);
      if (p < 1) requestAnimationFrame(step);
    })(performance.now());
  };
  function initCounts() {
    var els = $$("[data-count]");
    if (!els.length) return;
    var io = "IntersectionObserver" in window ? new IntersectionObserver(function (ents) {
      ents.forEach(function (en) {
        if (en.isIntersecting) { io.unobserve(en.target); CLRI.countTo(en.target, parseFloat(en.target.getAttribute("data-count")) || 0); }
      });
    }, { threshold: .2 }) : null;
    els.forEach(function (el) {
      if (el.hasAttribute("data-cur")) return;
      if (io) io.observe(el); else CLRI.countTo(el, parseFloat(el.getAttribute("data-count")) || 0);
    });
  }

  /* ---------- 3D tilt on KPI cards (fine pointers only, subtle) ---------- */
  function initTilt() {
    if (reduce || !fine) return;
    $$(".px-kpi").forEach(function (card) {
      var raf = 0;
      card.addEventListener("pointermove", function (e) {
        var r = card.getBoundingClientRect(), px = (e.clientX - r.left) / r.width, py = (e.clientY - r.top) / r.height;
        cancelAnimationFrame(raf);
        raf = requestAnimationFrame(function () {
          card.classList.add("is-tilting");
          card.style.setProperty("--ry", ((px - .5) * 9).toFixed(2) + "deg");
          card.style.setProperty("--rx", ((.5 - py) * 7).toFixed(2) + "deg");
          card.style.setProperty("--mx", (px * 100).toFixed(1) + "%");
          card.style.setProperty("--my", (py * 100).toFixed(1) + "%");
        });
      });
      card.addEventListener("pointerleave", function () {
        cancelAnimationFrame(raf);
        card.classList.remove("is-tilting");
        card.style.setProperty("--rx", "0deg"); card.style.setProperty("--ry", "0deg");
        card.style.setProperty("--mx", "50%"); card.style.setProperty("--my", "0%");
      });
    });
  }

  /* ---------- Staggered reveal ---------- */
  $$(".px-reveal").forEach(function (el, i) { el.style.animationDelay = Math.min(i * 55, 520) + "ms"; });

  /* ---------- Dropdown menus (exports etc.) ---------- */
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-px-menu]");
    $$(".px-menu-panel").forEach(function (p) {
      var owner = p.parentElement.querySelector("[data-px-menu]");
      if (btn && owner === btn) { p.hidden = !p.hidden; btn.setAttribute("aria-expanded", String(!p.hidden)); }
      else if (!e.target.closest(".px-menu-panel")) { p.hidden = true; if (owner) owner.setAttribute("aria-expanded", "false"); }
    });
  });

  /* ---------- Modal helper ---------- */
  var modalEl = null, lastFocus = null;
  window.CLRI.modal = {
    open: function (html, opts) {
      lastFocus = document.activeElement;
      if (!modalEl) {
        modalEl = document.createElement("div");
        modalEl.className = "px-modal"; modalEl.setAttribute("role", "dialog"); modalEl.setAttribute("aria-modal", "true");
        modalEl.innerHTML = '<div class="px-modal-backdrop"></div><div class="px-modal-box"><button type="button" class="px-iconbtn px-modal-close" aria-label="Close"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg></button><div class="px-modal-body"></div></div>';
        document.body.appendChild(modalEl);
        modalEl.querySelector(".px-modal-backdrop").addEventListener("click", CLRI.modal.close);
        modalEl.querySelector(".px-modal-close").addEventListener("click", CLRI.modal.close);
      }
      modalEl.setAttribute("aria-label", (opts && opts.label) || "Details");
      modalEl.querySelector(".px-modal-body").innerHTML = html;
      modalEl.hidden = false;
      modalEl.querySelector(".px-modal-close").focus();
      return modalEl.querySelector(".px-modal-body");
    },
    close: function () { if (modalEl) modalEl.hidden = true; if (lastFocus && lastFocus.focus) lastFocus.focus(); }
  };

  /* ---------- Notification panel ---------- */
  var bell = $("#px-bell"), panel = $("#px-notif"), countEl = $("#px-bell-count"), lastCount = null;
  var ICONS = {
    alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17h.01"/>',
    complaint: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2Z"/>',
    case: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M9 9h6M9 13h6"/>',
    message: '<path d="M4 4h16v16H4z"/><path d="m4 6 8 7 8-7"/>'
  };
  var TONE = { Critical: "var(--band-critical)", High: "var(--band-high)", Medium: "var(--band-medium)", Low: "var(--band-low)", info: "var(--teal)" };
  function relTime(iso) {
    if (!iso) return "";
    var d = new Date(iso + (iso.indexOf("Z") < 0 && iso.indexOf("+") < 0 ? "Z" : "")), s = Math.max(0, (Date.now() - d.getTime()) / 1000);
    if (s < 60) return "just now"; if (s < 3600) return Math.floor(s / 60) + " min ago";
    if (s < 86400) return Math.floor(s / 3600) + " h ago"; return Math.floor(s / 86400) + " d ago";
  }
  window.CLRI.relTime = relTime;
  function renderNotifs(data) {
    var list = $("#px-notif-list");
    if (!list) return;
    var items = data.items || [];
    list.innerHTML = items.length ? items.map(function (n) {
      return '<a class="px-notif-item" href="' + esc(n.url) + '" style="--c:' + (TONE[n.severity] || TONE.info) + '">' +
        '<span class="px-notif-ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + (ICONS[n.kind] || ICONS.alert) + '</svg></span>' +
        '<span><b>' + esc(n.title) + '</b><span>' + esc(n.detail) + '</span><time>' + esc(relTime(n.time)) + '</time></span></a>';
    }).join("") : '<div class="px-notif-empty">You\'re all caught up — nothing needs attention right now.</div>';
    var n = data.count || 0;
    if (countEl) { countEl.textContent = n > 99 ? "99+" : n; countEl.hidden = !n; }
    if (bell) { if (lastCount !== null && n > lastCount) { bell.classList.remove("has-new"); void bell.offsetWidth; bell.classList.add("has-new"); } }
    lastCount = n;
  }
  function loadNotifs() {
    if (!bell) return;
    fetch("/api/notifications", { credentials: "same-origin" }).then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (d) renderNotifs(d); }).catch(function () {});
  }
  function closeNotif() { if (panel && !panel.hidden) { panel.hidden = true; bell && bell.setAttribute("aria-expanded", "false"); } }
  if (bell && panel) {
    bell.addEventListener("click", function (e) {
      e.stopPropagation(); panel.hidden = !panel.hidden; bell.setAttribute("aria-expanded", String(!panel.hidden));
      if (!panel.hidden) loadNotifs();
    });
    document.addEventListener("click", function (e) { if (!e.target.closest("#px-notif") && !e.target.closest("#px-bell")) closeNotif(); });
    loadNotifs(); setInterval(function () { if (!document.hidden) loadNotifs(); }, 60000);
  }

  function boot() { initCounts(); initTilt(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
