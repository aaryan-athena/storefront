/* Storefront allocation planner (Part 2).
   Four views (form, confirm, result, rejected) switched by the URL hash so the back button works.
   The Python allocator at /api/allocate does all the arithmetic and all the validation. */
(function () {
  "use strict";

  var CFG = window.ALLOCATOR || {};
  var BUCKETS = CFG.buckets || {};
  var KEYS = Object.keys(BUCKETS);
  var STORE_KEY = "storefront.allocator.v1";
  var ASSESS_KEY = "storefront.session.v1";
  var MAX_GRANTS = 10;
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var form = document.getElementById("al-form");
  var money = new Intl.NumberFormat("en-CA", { style: "currency", currency: "CAD" });
  var money0 = new Intl.NumberFormat("en-CA", { style: "currency", currency: "CAD", maximumFractionDigits: 0 });

  var state = { grants: [{}], deliberate: [], flags: null, confirmed: {}, result: null, reasons: null };
  var authApi = null;

  // ---------- helpers ----------
  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function radio(n) { var el = form.querySelector('input[name="' + n + '"]:checked'); return el ? el.value : ""; }
  function setRadio(n, v) {
    form.querySelectorAll('input[name="' + n + '"]').forEach(function (el) { el.checked = el.value === v; });
  }
  function num(s) { var x = parseFloat(String(s == null ? "" : s).replace(/[$,\s]/g, "")); return isFinite(x) ? x : NaN; }
  function pct(x) { return x <= 0 ? "0%" : x < 0.01 ? "under 1%" : Math.round(x * 100) + "%"; }
  function storage() { try { return window.sessionStorage; } catch (e) { return null; } }
  function label(key) { return (BUCKETS[key] || [key])[0]; }

  // ---------- the money: one block per amount ----------
  function grantHtml(i, g, count) {
    var restricted = !!g.restricted;
    var allowed = g.allowed || [];
    var checks = KEYS.map(function (k) {
      return '<label class="option-card"><input type="checkbox" name="allowed-' + i + '" value="' + k + '"' + (allowed.indexOf(k) !== -1 ? " checked" : "") + '>' +
        '<span class="indicator indicator--checkbox" aria-hidden="true"></span><span class="option-card-label"><span class="bucket-dot bucket-' + k + '" aria-hidden="true"></span>' + esc(label(k)) + "</span></label>";
    }).join("");
    function rule(v, text) {
      return '<label class="option-card"><input type="radio" name="restricted-' + i + '" value="' + v + '"' + ((v === "yes") === restricted ? " checked" : "") + '>' +
        '<span class="indicator indicator--radio" aria-hidden="true"></span><span class="option-card-label">' + text + "</span></label>";
    }
    return '<div class="grant-block" data-grant="' + i + '">' +
      (count > 1 ? '<div class="grant-head"><span class="grant-tag">Amount ' + (i + 1) + '</span><button type="button" class="text-button" data-remove-grant="' + i + '">Remove<span class="sr-only"> amount ' + (i + 1) + "</span></button></div>" : "") +
      '<div class="side-by-side-row">' +
        '<div class="question-block" id="q-amount-' + i + '">' +
          '<label class="question-label" for="amount-' + i + '">Amount to allocate</label>' +
          '<div class="field-gap"><div class="money-input money-input--lg"><span aria-hidden="true">$</span><input type="text" id="amount-' + i + '" inputmode="decimal" data-money value="' + esc(g.amount || "") + '"></div></div>' +
        "</div>" +
        '<div class="question-block" id="q-name-' + i + '">' +
          '<label class="question-label" for="name-' + i + '">What is this money? <span class="optional">(optional)</span></label>' +
          '<div class="field-gap"><input class="text-input text-input--full" type="text" id="name-' + i + '" maxlength="80" placeholder="For example, Starter Company Plus" value="' + esc(g.name || "") + '"></div>' +
        "</div>" +
      "</div>" +
      '<fieldset class="question-block" id="q-allowed-' + i + '">' +
        '<legend class="question-label">Are there rules on what this money can pay for?</legend>' +
        '<p class="hint-text">Many grants may only be spent on certain costs. If you are not sure, check the funding agreement.</p>' +
        '<div class="option-cards option-cards--grid-2">' + rule("no", "No, it can pay for anything") + rule("yes", "Yes, only certain costs") + "</div>" +
        '<div class="allowed-box"' + (restricted ? "" : " hidden") + '><span class="mini-label">It may pay for</span>' +
          '<div class="option-cards option-cards--grid-2">' + checks + "</div></div>" +
      "</fieldset>" +
    "</div>";
  }
  function readGrants() {
    return Array.prototype.map.call(document.querySelectorAll("[data-grant]"), function (el) {
      var i = el.getAttribute("data-grant");
      return {
        amount: $("amount-" + i).value.trim(),
        name: $("name-" + i).value.trim(),
        restricted: radio("restricted-" + i) === "yes",
        allowed: Array.prototype.map.call(form.querySelectorAll('input[name="allowed-' + i + '"]:checked'), function (c) { return c.value; })
      };
    });
  }
  function renderGrants(list) {
    state.grants = list.length ? list : [{}];
    $("al-grants").innerHTML = state.grants.map(function (g, i) { return grantHtml(i, g, state.grants.length); }).join("");
    $("al-add-grant").hidden = state.grants.length >= MAX_GRANTS;
  }

  // ---------- form state ----------
  function collect() {
    var spending = {};
    KEYS.forEach(function (k) { spending[k] = $("spend-" + k).value.trim(); });
    var learn = $("learn");
    return {
      grants: readGrants(),
      sector: $("sector").value,
      employees: $("employees").value.trim(),
      spending: spending,
      from_books: radio("from_books") === "books",
      source: radio("from_books"),
      revenue_trend: radio("revenue_trend") || null,
      profit_status: radio("profit_status") || null,
      learn: !!(learn && learn.checked)
    };
  }
  function restore(a) {
    if (!a) return;
    renderGrants(a.grants || [{}]);
    if (a.sector) $("sector").value = a.sector;
    if (a.employees != null) $("employees").value = a.employees;
    KEYS.forEach(function (k) { $("spend-" + k).value = (a.spending && a.spending[k]) || ""; });
    setRadio("from_books", a.source || "");
    setRadio("revenue_trend", a.revenue_trend || "");
    setRadio("profit_status", a.profit_status || "");
    if ($("learn") && a.learn === false) $("learn").checked = false;
    updateSpendTotal();
  }
  function save() {
    var s = storage(); if (!s) return;
    try {
      s.setItem(STORE_KEY, JSON.stringify({
        answers: collect(), deliberate: state.deliberate, flags: state.flags, confirmed: state.confirmed,
        result: state.result, reasons: state.reasons
      }));
    } catch (e) { /* storage full or blocked */ }
  }
  function load() {
    var s = storage(); if (!s) return null;
    try { return JSON.parse(s.getItem(STORE_KEY) || "null"); } catch (e) { return null; }
  }
  /** Sector and head count from the eligibility check in this tab, if there was one. */
  function fromAssessment() {
    var s = storage(); if (!s) return null;
    try {
      var a = (JSON.parse(s.getItem(ASSESS_KEY) || "null") || {}).answers;
      return a && (a.sector || a.fte) ? { sector: a.sector, employees: a.fte ? String(Math.max(1, Math.round(Number(a.fte)))) : "" } : null;
    } catch (e) { return null; }
  }
  function prefillBusiness(p) {
    if (!p) return false;
    var did = false;
    if (p.sector && !$("sector").value && CFG.sectors[p.sector]) { $("sector").value = p.sector; did = true; }
    if (p.employees && !$("employees").value) { $("employees").value = p.employees; did = true; }
    return did;
  }

  // ---------- spending total ----------
  function updateSpendTotal() {
    var vals = {}, total = 0;
    KEYS.forEach(function (k) { var x = num($("spend-" + k).value); vals[k] = x > 0 ? x : 0; total += vals[k]; });
    $("al-spend-total").textContent = money0.format(total);
    KEYS.forEach(function (k) {
      var el = document.querySelector('[data-share="' + k + '"]');
      el.textContent = total > 0 && $("spend-" + k).value.trim() !== "" ? pct(vals[k] / total) : "";
    });
  }

  // ---------- errors ----------
  function clearErrors() {
    form.querySelectorAll(".has-error").forEach(function (el) { el.classList.remove("has-error"); });
    $("al-errors").hidden = true;
  }
  function showErrors(list) {
    clearErrors();
    go("form", true);
    $("al-error-list").innerHTML = list.map(function (e) {
      var q = e.field ? $("q-" + e.field) : null;
      if (q) q.classList.add("has-error");
      return "<li>" + (q ? '<a href="#q-' + esc(e.field) + '" data-field="' + esc(e.field) + '">' + esc(e.message) + "</a>" : esc(e.message)) + "</li>";
    }).join("");
    var box = $("al-errors");
    box.hidden = false;
    box.classList.remove("shake"); void box.offsetWidth; box.classList.add("shake");
    var top = box.getBoundingClientRect().top + window.scrollY - 100;
    window.scrollTo({ top: Math.max(0, top), behavior: reduceMotion ? "auto" : "smooth" });
    box.focus({ preventScroll: true });
  }
  function focusField(field) {
    var q = $("q-" + field);
    if (!q) return;
    q.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "center" });
    var target = q.querySelector("input:not([type=hidden]), select");
    if (target) target.focus({ preventScroll: true });
  }

  // ---------- submit ----------
  function setBusy(on, btn, text) {
    btn.disabled = on;
    if (!btn.dataset.label) btn.dataset.label = btn.textContent;
    btn.textContent = on ? text : btn.dataset.label;
    btn.closest("main").classList.toggle("is-busy", on);
  }
  function submit(btn) {
    var a = collect();
    var body = {
      grants: a.grants, sector: a.sector, employees: a.employees, spending: a.spending,
      from_books: a.from_books, revenue_trend: a.revenue_trend, profit_status: a.profit_status,
      deliberate: state.deliberate, learn: a.learn
    };
    setBusy(true, btn, "Working it out");
    var tokenP = authApi && authApi.user && a.learn ? authApi.token().catch(function () { return null; }) : Promise.resolve(null);
    var started = Date.now();
    tokenP.then(function (token) {
      var headers = { "Content-Type": "application/json" };
      if (token) headers.Authorization = "Bearer " + token;
      return fetch("/api/allocate", { method: "POST", headers: headers, body: JSON.stringify(body) });
    })
      .then(function (r) { return r.json().then(function (d) { return { status: r.status, data: d }; }); })
      .then(function (res) {
        var d = res.data || {};
        if (d.status === "invalid") { showErrors(d.errors || []); return; }
        if (res.status !== 200) throw new Error("HTTP " + res.status);
        var wait = reduceMotion ? 0 : Math.max(0, 400 - (Date.now() - started));
        return new Promise(function (r) { setTimeout(r, wait); }).then(function () { handle(d, a); });
      })
      .catch(function () {
        showErrors([{ message: "The allocation could not be worked out. Check your connection and try again." }]);
      })
      .then(function () { setBusy(false, btn); });
  }
  function handle(d, answers) {
    clearErrors();
    state.result = state.reasons = null;
    if (d.status === "confirm") {
      state.flags = d.flags;
      state.confirmed = {};
      renderFlags();
      save();
      go("confirm");
    } else if (d.status === "rejected") {
      state.reasons = d.reasons;
      renderRejected();
      save();
      go("rejected");
    } else {
      state.result = d;
      state.flags = null;
      renderResult(d);
      save();
      go("result");
      if (authApi && authApi.user) authApi.saveAnswers("allocator", answers);
    }
  }

  // ---------- view: check the figures ----------
  function rangeBar(f) {
    var maxX = Math.min(1, Math.max(f.typical_high, f.reported) * 1.25 + 0.02);
    function at(x) { return Math.max(0, Math.min(100, (x / maxX) * 100)).toFixed(2) + "%"; }
    return '<div class="range-viz" aria-hidden="true">' +
      '<div class="range-track"><span class="range-typical" style="left:' + at(f.typical_low) + ";width:calc(" + at(f.typical_high) + " - " + at(f.typical_low) + ')"></span>' +
      '<span class="range-you" style="left:' + at(f.reported) + '"></span></div>' +
      '<div class="range-labels"><span><i class="key-typical"></i>Typical: ' + (f.typical_low < 0.01 ? "under " + pct(f.typical_high) : pct(f.typical_low) + " to " + pct(f.typical_high)) + '</span><span><i class="key-you"></i>You: ' + pct(f.reported) + "</span></div>" +
    "</div>";
  }
  function renderFlags() {
    $("al-flags").innerHTML = (state.flags || []).map(function (f, i) {
      var st = state.confirmed[f.category];
      return '<article class="flag-card' + (st ? " is-confirmed" : "") + '" style="--i:' + i + '" data-flag="' + esc(f.category) + '">' +
        '<div class="flag-head"><span class="bucket-dot bucket-' + esc(f.category) + '" aria-hidden="true"></span><h2 class="flag-title">' + esc(f.label) + "</h2>" +
        (st ? '<span class="status-tag tag-open">Confirmed</span>' : "") + "</div>" +
        '<p class="flag-text">' + esc(f.message) + "</p>" + rangeBar(f) +
        '<div class="flag-actions">' +
          '<button type="button" class="flag-yes' + (st ? " is-on" : "") + '" data-confirm="' + esc(f.category) + '" aria-pressed="' + !!st + '">Yes, that is correct</button>' +
          '<button type="button" class="back-button" data-fix="' + esc(f.category) + '">No, let me fix it</button>' +
        "</div></article>";
    }).join("");
    updateContinue();
  }
  function updateContinue() {
    var all = (state.flags || []).every(function (f) { return state.confirmed[f.category]; });
    $("al-continue").disabled = !all;
  }

  // ---------- view: cannot allocate ----------
  function renderRejected() {
    $("al-reasons").innerHTML = (state.reasons || []).map(function (r) { return "<li>" + esc(r) + "</li>"; }).join("");
  }

  // ---------- view: the allocation ----------
  var FIRM_TEXT = { firm: "firm", likely: "likely", uncertain: "uncertain", generic: "generic" };
  function renderResult(d) {
    $("al-total").innerHTML = "<span>" + esc(money.format(d.total)) + "</span> to allocate";
    var funded = d.lines.filter(function (l) { return l.dollars > 0; });
    $("al-sub").textContent = funded.length === 0 ? "" :
      "Split across " + funded.length + " of the five cost categories" +
      (d.grants.length > 1 ? ", from " + d.grants.length + " separate amounts, each kept within its own rules." : ".") +
      " Each amount below says why it is there.";

    $("al-split-bar").innerHTML = d.lines.filter(function (l) { return l.share > 0; }).map(function (l, i) {
      return '<span class="bucket-' + esc(l.category) + '" style="--w:' + (l.share * 100).toFixed(3) + "%;--i:" + i + '" title="' + esc(l.label + ": " + money.format(l.dollars)) + '"></span>';
    }).join("");
    $("al-split-cap").innerHTML = d.lines.map(function (l) {
      return '<span><i class="bucket-dot bucket-' + esc(l.category) + '"></i>' + esc(l.label) + " <strong>" + pct(l.share) + "</strong></span>";
    }).join("");
    $("al-generic-note").hidden = !d.generic;

    $("al-lines").innerHTML = d.lines.map(function (l, i) {
      var from = d.grants.length > 1 && l.by_grant.length
        ? '<p class="line-from"><span class="mini-label">Paid from</span>' + l.by_grant.map(function (g) { return esc(g.name) + " " + esc(money.format(g.dollars)); }).join(" &middot; ") + "</p>"
        : "";
      return '<article class="alloc-line' + (l.dollars > 0 ? "" : " is-zero") + '" style="--i:' + i + '">' +
        '<div class="line-top">' +
          '<h2 class="line-name"><span class="bucket-dot bucket-' + esc(l.category) + '" aria-hidden="true"></span>' + esc(l.label) + "</h2>" +
          '<span class="firm-tag firm-' + esc(l.firmness) + '">' + esc(FIRM_TEXT[l.firmness] || l.firmness) + "</span>" +
          '<strong class="line-amount">' + esc(money.format(l.dollars)) + "</strong>" +
        "</div>" +
        '<div class="line-bar" aria-hidden="true"><span class="bucket-' + esc(l.category) + '" style="--w:' + (l.share * 100).toFixed(3) + '%"></span></div>' +
        '<p class="line-reason">' + esc(l.reason) + "</p>" + from +
      "</article>";
    }).join("");

    var foot = "Typical splits come from Statistics Canada industry averages" +
      (d.learned ? ", adjusted by what businesses like yours that are doing well actually spend (" + d.segment + ")." : ".") +
      " This is a suggestion, not accounting advice; check any restricted money against its funding agreement.";
    if (d.saved_for_learning) foot += " Your anonymous record has been saved to improve these targets.";
    $("al-footer").innerHTML = esc(foot) + ' <a class="inline-link" href="' + esc(CFG.methodologyUrl) + '">How the split is worked out</a>';
  }

  // ---------- views / routing ----------
  var views = document.querySelectorAll("[data-view]");
  var FOCUS = { result: "al-total", confirm: "al-confirm-title", rejected: "al-rejected-title" };
  var TITLES = { form: "Allocation planner", confirm: "Check these figures", result: "Your allocation", rejected: "We cannot allocate this yet" };
  function current() {
    var h = location.hash.replace(/^#\/?/, "");
    if (h === "result" && state.result) return "result";
    if (h === "confirm" && state.flags) return "confirm";
    if (h === "rejected" && state.reasons) return "rejected";
    return "form";
  }
  function show(name, keepScroll) {
    views.forEach(function (v) {
      var on = v.getAttribute("data-view") === name;
      v.hidden = !on;
      if (on && !reduceMotion) { v.classList.remove("view-enter"); void v.offsetWidth; v.classList.add("view-enter"); }
    });
    document.title = TITLES[name] + " · Storefront";
    if (!keepScroll) window.scrollTo(0, 0);
    if (FOCUS[name]) $(FOCUS[name]).focus({ preventScroll: true });
  }
  function go(name, keepScroll) {
    var hash = name === "form" ? "" : "#" + name;
    if (location.hash !== hash) history.pushState(null, "", hash || location.pathname);
    show(current(), keepScroll && current() === "form");
  }
  window.addEventListener("popstate", function () { show(current()); });

  // ---------- events ----------
  document.addEventListener("click", function (ev) {
    var t;
    if ((t = ev.target.closest("[data-route]"))) { ev.preventDefault(); go(t.getAttribute("data-route")); return; }
    if ((t = ev.target.closest("[data-remove-grant]"))) {
      var list = readGrants(); list.splice(Number(t.getAttribute("data-remove-grant")), 1);
      renderGrants(list); onEdit(); return;
    }
    if (ev.target.closest("#al-add-grant")) {
      var g = readGrants(); g.push({ restricted: true });
      renderGrants(g); onEdit();
      var input = $("amount-" + (g.length - 1)); if (input) input.focus();
      return;
    }
    if ((t = ev.target.closest("[data-confirm]"))) {
      var c = t.getAttribute("data-confirm");
      state.confirmed[c] = !state.confirmed[c];
      renderFlags(); save();
      var again = document.querySelector('[data-confirm="' + c + '"]'); if (again) again.focus();
      return;
    }
    if ((t = ev.target.closest("[data-fix]"))) {
      var field = "spend-" + t.getAttribute("data-fix");
      go("form");
      setTimeout(function () { var q = $("q-" + field); if (q) q.classList.add("has-error"); focusField(field); }, 60);
      return;
    }
    if ((t = ev.target.closest("#al-error-list a[data-field]"))) { ev.preventDefault(); focusField(t.getAttribute("data-field")); }
  });

  $("al-continue").addEventListener("click", function () {
    var add = (state.flags || []).map(function (f) { return f.category; });
    add.forEach(function (c) { if (state.deliberate.indexOf(c) === -1) state.deliberate.push(c); });
    submit($("al-continue"));
  });
  form.addEventListener("submit", function (ev) { ev.preventDefault(); submit($("al-go")); });
  // Enter in a field submits only from the submit button, never half-way through the form.
  form.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter" && ev.target.tagName === "INPUT" && ev.target.type !== "submit") ev.preventDefault();
  });

  function onEdit(ev) {
    if (ev) {
      var q = ev.target.closest(".question-block, .spend-row");
      if (q) q.classList.remove("has-error");
      if (ev.target.name && /^restricted-/.test(ev.target.name)) {
        var box = ev.target.closest("fieldset").querySelector(".allowed-box");
        box.hidden = ev.target.value !== "yes";
      }
      // Figures changed: earlier confirmations no longer apply to them.
      if (ev.target.id && /^spend-/.test(ev.target.id)) { state.deliberate = []; state.confirmed = {}; }
    }
    updateSpendTotal();
    save();
  }
  form.addEventListener("input", onEdit);
  form.addEventListener("change", onEdit);
  form.addEventListener("focusout", function (ev) {
    if (!ev.target.hasAttribute("data-money")) return;
    var x = num(ev.target.value);
    if (ev.target.value.trim() !== "" && isFinite(x) && x >= 0) ev.target.value = x.toLocaleString("en-CA", { maximumFractionDigits: 2 });
  });
  $("al-print").addEventListener("click", function () { window.print(); });
  $("al-reset").addEventListener("click", function () {
    form.reset();
    state = { grants: [{}], deliberate: [], flags: null, confirmed: {}, result: null, reasons: null };
    renderGrants([{}]);
    clearErrors();
    var s = storage(); if (s) try { s.removeItem(STORE_KEY); } catch (e) { /* ignore */ }
    updateSpendTotal();
    $("amount-0").focus();
  });

  // ---------- start ----------
  var saved = load();
  if (saved && saved.answers) {
    restore(saved.answers);
    state.deliberate = saved.deliberate || [];
    state.flags = saved.flags || null;
    state.confirmed = saved.confirmed || {};
    state.reasons = saved.reasons || null;
    state.result = saved.result || null;
    if (state.result) renderResult(state.result);
    if (state.flags) renderFlags();
    if (state.reasons) renderRejected();
  } else {
    renderGrants([{}]);
    prefillBusiness(fromAssessment());
  }
  updateSpendTotal();
  show(current());

  // Signed in: record the visit, and bring back saved answers when this tab has none.
  window.SFAuth.ready.then(function (api) {
    authApi = api;  // api.user follows sign-in and sign-out from here on
    if (!api || !api.user) return;
    api.touch("allocator");
    if (saved && saved.answers) return;
    Promise.all([api.loadAnswers("allocator"), api.loadAnswers("register")]).then(function (r) {
      if (load()) return;  // the owner started typing meanwhile
      if (r[0]) { restore(r[0]); save(); return; }
      if (r[1]) prefillBusiness({ sector: r[1].sector, employees: r[1].fte ? String(Math.max(1, Math.round(Number(r[1].fte)))) : "" });
    });
  });
})();
