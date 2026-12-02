/* CLRI app shell: command palette, collapsible sidebar, breadcrumbs,
   table tools, saved views, colour-blind palette, offline queue, PWA. */
(function () {
  "use strict";
  var root = document.documentElement;
  var CFG = window.CLRI_CFG || {};
  function $(s, c) { return (c || document).querySelector(s); }
  function $$(s, c) { return Array.prototype.slice.call((c || document).querySelectorAll(s)); }
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function store(key, val) { try { if (val === undefined) return localStorage.getItem(key); localStorage.setItem(key, val); } catch (e) { return null; } }

  window.CLRI = window.CLRI || {};

  /* ---------- Colour-blind palette ---------- */
  var palBtn = $("#palette-toggle");
  function applyPalette(on) {
    if (on) root.setAttribute("data-palette", "cb"); else root.removeAttribute("data-palette");
    if (palBtn) palBtn.setAttribute("aria-pressed", on ? "true" : "false");
    store("clri-palette", on ? "cb" : "");
  }
  if (palBtn) {
    palBtn.setAttribute("aria-pressed", root.getAttribute("data-palette") === "cb" ? "true" : "false");
    palBtn.addEventListener("click", function () {
      applyPalette(root.getAttribute("data-palette") !== "cb");
      if (window.showToast) window.showToast(root.getAttribute("data-palette") === "cb" ? "Colour-blind friendly colours on — reload charts to apply" : "Standard colours restored", "success");
    });
  }

  /* ---------- Collapsible sidebar ---------- */
  var sbBtn = $("#sidebar-toggle");
  if (sbBtn) {
    function syncSb() {
      var c = root.classList.contains("sb-collapsed");
      sbBtn.setAttribute("aria-expanded", c ? "false" : "true");
      sbBtn.setAttribute("aria-label", c ? "Expand sidebar" : "Collapse sidebar");
    }
    syncSb();
    sbBtn.addEventListener("click", function () {
      root.classList.toggle("sb-collapsed");
      store("clri-sidebar", root.classList.contains("sb-collapsed") ? "collapsed" : "open");
      syncSb();
    });
    $$(".app-sidebar a").forEach(function (a) { a.setAttribute("title", a.textContent.trim()); });
  }

  /* ---------- Breadcrumbs ---------- */
  (function () {
    var main = $(".app-main");
    var active = $(".app-sidebar a.active");
    if (!main || !active || $(".crumbs")) return;
    var group = "", n = active.previousElementSibling;
    while (n && !n.classList.contains("sidebar-group-label")) n = n.previousElementSibling;
    if (n) group = n.textContent.trim();
    var h1 = $("h1", main);
    var here = active.textContent.trim();
    var detail = h1 ? h1.textContent.trim().replace(/\s+/g, " ") : "";
    var nav = document.createElement("nav");
    nav.className = "crumbs"; nav.setAttribute("aria-label", "Breadcrumb");
    var parts = ['<a href="/dashboard">Home</a>'];
    if (group && group !== "Overview" && group !== "You") parts.push("<span>" + esc(group) + "</span>");
    var onList = location.pathname === active.getAttribute("href");
    parts.push(onList ? '<span aria-current="page">' + esc(here) + "</span>" : '<a href="' + esc(active.getAttribute("href")) + '">' + esc(here) + "</a>");
    if (!onList && detail && detail !== here) parts.push('<span aria-current="page">' + esc(detail.slice(0, 48)) + "</span>");
    nav.innerHTML = parts.join('<span class="sep">›</span>');
    main.insertBefore(nav, main.firstChild);
  })();

  /* ---------- Command palette ---------- */
  var pal = $("#palette"), input = $("#palette-input"), list = $("#palette-results");
  if (pal && input && list) {
    var items = [], sel = 0, timer = null, reqId = 0;
    function pages() {
      return $$(".app-sidebar a").map(function (a) {
        var g = "", n = a.previousElementSibling;
        while (n && !n.classList.contains("sidebar-group-label")) n = n.previousElementSibling;
        if (n) g = n.textContent.trim();
        return { type: "Pages", label: a.textContent.trim(), hint: g, href: a.getAttribute("href") };
      });
    }
    function actions() {
      return [
        { type: "Actions", label: "Toggle light / dark theme", hint: "Appearance", run: function () { var t = $("#theme-toggle"); t && t.click(); } },
        { type: "Actions", label: "Colour-blind friendly colours", hint: "Accessibility", run: function () { palBtn && palBtn.click(); } },
        { type: "Actions", label: "Collapse / expand sidebar", hint: "Layout", run: function () { sbBtn && sbBtn.click(); } },
        { type: "Actions", label: "Language: తెలుగు", hint: "Language", run: function () { setLang("te"); } },
        { type: "Actions", label: "Language: हिन्दी", hint: "Language", run: function () { setLang("hi"); } },
        { type: "Actions", label: "Language: English", hint: "Language", run: function () { setLang("en"); } },
      ];
    }
    function score(label, q) {
      label = label.toLowerCase();
      if (!q) return 1;
      if (label.indexOf(q) === 0) return 3;
      if (label.indexOf(q) > -1) return 2;
      var i = 0; for (var k = 0; k < label.length && i < q.length; k++) if (label[k] === q[i]) i++;
      return i === q.length ? 1 : 0;
    }
    function render() {
      var out = [], last = "";
      items.forEach(function (it, idx) {
        if (it.type !== last) { out.push('<li class="palette-group" role="presentation">' + esc(it.type) + "</li>"); last = it.type; }
        out.push('<li><a class="palette-item" role="option" data-i="' + idx + '" href="' + esc(it.href || "#") + '" aria-selected="' + (idx === sel) + '">' +
          (it.color ? '<span class="dot" style="background:' + esc(it.color) + '"></span>' : "") +
          "<span>" + esc(it.label) + "</span><small>" + esc(it.hint || "") + "</small></a></li>");
      });
      list.innerHTML = out.length ? out.join("") : '<li class="palette-empty">No matches. Try a child ID, village or district.</li>';
      var s = $('[aria-selected="true"]', list); if (s && s.scrollIntoView) s.scrollIntoView({ block: "nearest" });
    }
    function build(q, children) {
      q = q.toLowerCase().trim();
      var local = pages().concat(actions()).map(function (it) { it.s = score(it.label + " " + (it.hint || ""), q); return it; })
        .filter(function (it) { return it.s > 0; }).sort(function (a, b) { return b.s - a.s; }).slice(0, q ? 8 : 12);
      items = (children || []).map(function (c) { return { type: "Children", label: c.label, hint: c.place + " · " + c.score, href: c.url, color: c.color }; }).concat(local);
      sel = 0; render();
    }
    function open() { pal.hidden = false; input.value = ""; build(""); setTimeout(function () { input.focus(); }, 10); document.body.style.overflow = "hidden"; }
    function close() { pal.hidden = true; document.body.style.overflow = ""; }
    function go(it) {
      if (!it) return;
      close();
      if (it.run) it.run(); else if (it.href) location.href = it.href;
    }
    input.addEventListener("input", function () {
      var q = input.value;
      build(q, null);
      clearTimeout(timer);
      if (q.trim().length < 2 || !CFG.searchUrl) return;
      var my = ++reqId;
      timer = setTimeout(function () {
        fetch(CFG.searchUrl + "?q=" + encodeURIComponent(q.trim()), { headers: { Accept: "application/json" } })
          .then(function (r) { return r.ok ? r.json() : { children: [] }; })
          .then(function (d) { if (my === reqId && !pal.hidden) build(input.value, d.children); })
          .catch(function () {});
      }, 180);
    });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); sel = Math.min(sel + 1, items.length - 1); render(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(sel - 1, 0); render(); }
      else if (e.key === "Enter") { e.preventDefault(); go(items[sel]); }
    });
    list.addEventListener("click", function (e) {
      var a = e.target.closest(".palette-item"); if (!a) return;
      e.preventDefault(); go(items[+a.getAttribute("data-i")]);
    });
    list.addEventListener("mousemove", function (e) {
      var a = e.target.closest(".palette-item"); if (!a) return;
      var i = +a.getAttribute("data-i"); if (i !== sel) { sel = i; $$(".palette-item", list).forEach(function (n) { n.setAttribute("aria-selected", +n.getAttribute("data-i") === sel); }); }
    });
    pal.addEventListener("click", function (e) { if (e.target.hasAttribute("data-palette-close")) close(); });
    var openBtn = $("#palette-open"); if (openBtn) openBtn.addEventListener("click", open);
    document.addEventListener("keydown", function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); pal.hidden ? open() : close(); }
      else if (e.key === "Escape" && !pal.hidden) close();
      else if (e.key === "/" && pal.hidden && !/input|textarea|select/i.test((document.activeElement || {}).tagName || "") && CFG.loggedIn) { e.preventDefault(); open(); }
    });
  }

  /* ---------- Table tools: column chooser ---------- */
  $$("table.data-table").forEach(function (table, ti) {
    var heads = $$("thead th", table);
    if (heads.length < 5 || table.hasAttribute("data-no-cols")) return;
    var key = "clri-cols:" + location.pathname + ":" + ti;
    var hidden = []; try { hidden = JSON.parse(store(key) || "[]"); } catch (e) {}
    function apply() {
      $$("tr", table).forEach(function (tr) { $$("th,td", tr).forEach(function (c, i) { c.classList.toggle("is-col-hidden", hidden.indexOf(i) > -1); }); });
    }
    var wrap = table.closest(".table-wrap") || table.parentNode;
    var tools = document.createElement("div"); tools.className = "table-tools";
    tools.innerHTML = '<button type="button" class="btn-xs" aria-haspopup="true" aria-expanded="false">Columns</button><div class="col-menu" hidden></div>';
    var btn = $("button", tools), menu = $(".col-menu", tools);
    menu.innerHTML = heads.map(function (h, i) {
      var name = h.textContent.trim() || "Column " + (i + 1);
      return '<label><input type="checkbox" data-c="' + i + '"' + (hidden.indexOf(i) < 0 ? " checked" : "") + "> " + esc(name) + "</label>";
    }).join("");
    btn.addEventListener("click", function () { menu.hidden = !menu.hidden; btn.setAttribute("aria-expanded", String(!menu.hidden)); });
    document.addEventListener("click", function (e) { if (!tools.contains(e.target)) { menu.hidden = true; btn.setAttribute("aria-expanded", "false"); } });
    menu.addEventListener("change", function (e) {
      var i = +e.target.getAttribute("data-c");
      hidden = hidden.filter(function (x) { return x !== i; });
      if (!e.target.checked) hidden.push(i);
      store(key, JSON.stringify(hidden)); apply();
    });
    wrap.parentNode.insertBefore(tools, wrap);
    apply();
  });

  /* ---------- Saved filter views (children list) ---------- */
  var sv = $("#saved-views");
  if (sv) {
    var SKEY = "clri-views:" + location.pathname;
    var presets = [
      { name: "Critical risk", qs: "risk=Critical" },
      { name: "High risk", qs: "risk=High" },
      { name: "Dropped out", qs: "dropout=Yes" },
      { name: "Girls · High risk", qs: "gender=Female&risk=High" },
    ];
    function mine() { try { return JSON.parse(store(SKEY) || "[]"); } catch (e) { return []; } }
    function paintViews() {
      var h = '<span class="label">Views</span>';
      presets.forEach(function (p) { h += '<span class="view-chip preset"><a href="?' + esc(p.qs) + '">' + esc(p.name) + "</a></span>"; });
      mine().forEach(function (v, i) { h += '<span class="view-chip"><a href="?' + esc(v.qs) + '">' + esc(v.name) + '</a><button type="button" data-del="' + i + '" aria-label="Delete view ' + esc(v.name) + '">×</button></span>'; });
      h += '<button type="button" class="btn-xs" id="save-view">+ Save current filters</button>';
      sv.innerHTML = h;
    }
    sv.addEventListener("click", function (e) {
      if (e.target.id === "save-view") {
        var qs = location.search.replace(/^\?/, "").replace(/(^|&)page=\d+/g, "").replace(/^&/, "");
        if (!qs) { window.showToast && window.showToast("Apply at least one filter first", "error"); return; }
        var name = prompt("Name this view:", "My view"); if (!name) return;
        var v = mine(); v.push({ name: name.slice(0, 30), qs: qs }); store(SKEY, JSON.stringify(v)); paintViews();
        window.showToast && window.showToast("View saved", "success");
      } else if (e.target.hasAttribute("data-del")) {
        var all = mine(); all.splice(+e.target.getAttribute("data-del"), 1); store(SKEY, JSON.stringify(all)); paintViews();
      }
    });
    paintViews();
  }


  /* ---------- Animated counters ([data-count]) ---------- */
  (function () {
    var els = $$("[data-count]");
    if (!els.length || (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches)) return;
    els.forEach(function (el) {
      var end = parseInt(el.getAttribute("data-count"), 10);
      if (isNaN(end) || end < 1) return;
      var t0 = null, dur = 1100;
      function step(ts) {
        if (t0 === null) t0 = ts;
        var p = Math.min((ts - t0) / dur, 1), eased = 1 - Math.pow(1 - p, 3);
        el.textContent = Math.round(end * eased).toLocaleString("en-IN");
        if (p < 1) requestAnimationFrame(step); else el.textContent = end.toLocaleString("en-IN");
      }
      requestAnimationFrame(step);
    });
  })();

  /* ---------- Language ---------- */
  function setLang(l) {
    store("clri-lang", l); root.setAttribute("lang", l);
    var sel = $("#lang-select"); if (sel) sel.value = l;
    if (window.CLRI_I18N) window.CLRI_I18N.apply(l);
  }
  window.CLRI.setLang = setLang;
  var langSel = $("#lang-select");
  if (langSel) { langSel.value = store("clri-lang") || "en"; langSel.addEventListener("change", function () { setLang(langSel.value); }); }

  /* ---------- Offline: banner, form queue, service worker ---------- */
  var banner = $("#offline-banner");
  function setOnline() { if (banner) banner.hidden = navigator.onLine; }
  var QKEY = "clri-offline-queue";
  function queue() { try { return JSON.parse(store(QKEY) || "[]"); } catch (e) { return []; } }
  function flush() {
    var q = queue(); if (!q.length || !navigator.onLine) return;
    var remaining = [], done = 0;
    (function next(i) {
      if (i >= q.length) {
        store(QKEY, JSON.stringify(remaining));
        if (done && window.showToast) window.showToast(done + " queued submission" + (done > 1 ? "s" : "") + " synced", "success");
        return;
      }
      var item = q[i], fd = new FormData();
      Object.keys(item.fields).forEach(function (k) { fd.append(k, item.fields[k]); });
      fetch(item.action, { method: "POST", body: fd, credentials: "same-origin" })
        .then(function (r) { if (r.ok || r.redirected) done++; else remaining.push(item); })
        .catch(function () { remaining.push(item); })
        .then(function () { next(i + 1); });
    })(0);
  }
  window.addEventListener("online", function () { setOnline(); flush(); });
  window.addEventListener("offline", setOnline);
  setOnline(); flush();
  $$("form[data-offline-queue]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (navigator.onLine) return;
      e.preventDefault();
      var fields = {}, skipped = false;
      new FormData(form).forEach(function (v, k) { if (typeof v === "string") fields[k] = v; else if (v && v.size) skipped = true; });
      var q = queue(); q.push({ action: form.getAttribute("action") || location.pathname, fields: fields, at: Date.now() });
      store(QKEY, JSON.stringify(q));
      if (window.showToast) window.showToast("You're offline — saved on this device and will send automatically" + (skipped ? " (attachments can't be queued; re-add them later)" : ""), "success");
      form.reset();
    });
  });
  if ("serviceWorker" in navigator && CFG.swUrl) {
    window.addEventListener("load", function () { navigator.serviceWorker.register(CFG.swUrl).catch(function () {}); });
  }
})();
