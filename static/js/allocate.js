/* Storefront Stage 2: spending plan.
   Grants come from this browser's Stage 1 results (sessionStorage) or hypothetical entries;
   the Python allocator at /api/allocate does the work. */
(function () {
  "use strict";
  var CFG = window.SF_PLAN || {};
  var BUCKETS = CFG.buckets || {};
  var ORDER = Object.keys(BUCKETS);
  var STAGE1_KEY = "storefront.session.v1";
  var PLAN_KEY = "storefront.plan.v1";
  var form = document.getElementById("al-form");
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var deliberate = [];
  var customSeq = 0;

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function store() { try { return window.sessionStorage; } catch (e) { return null; } }
  function read(key) { var s = store(); if (!s) return null; try { return JSON.parse(s.getItem(key) || "null"); } catch (e) { return null; } }
  function write(key, v) { var s = store(); if (!s) return; try { s.setItem(key, JSON.stringify(v)); } catch (e) { /* ignore */ } }
  function money(x, cents) {
    return "$" + Number(x).toLocaleString("en-CA", { minimumFractionDigits: cents ? 2 : 0, maximumFractionDigits: cents ? 2 : 0 });
  }
  function pct(x) { return x < 0.01 && x > 0 ? "under 1%" : Math.round(x * 100) + "%"; }
  function radio(n) { var el = form.querySelector('input[name="' + n + '"]:checked'); return el ? el.value : ""; }

  // ---------- grants from Stage 1 ----------
  var stage1 = read(STAGE1_KEY);
  var matches = stage1 && stage1.result ? stage1.result.open.filter(function (m) {
    return m.group === "grant" || m.group === "contest";
  }) : [];

  function grantRow(m) {
    var amt = m.typical_amount > 0 ? Math.round(m.typical_amount) : "";
    return '<div class="grant-pick" data-id="' + esc(m.id) + '">' +
      '<label class="grant-pick-check"><input type="checkbox" data-pick>' +
      '<span class="indicator indicator--checkbox" aria-hidden="true"></span>' +
      '<span class="grant-pick-text"><span class="grant-pick-name">' + esc(m.name) + '</span>' +
      '<span class="grant-pick-meta">' + esc(m.amount_text) + (m.typical_source && m.typical_source.indexOf("default") !== -1 ? " · typical amount is an estimate" : "") + '</span></span></label>' +
      '<span class="money-input"><span aria-hidden="true">$</span><input type="number" min="1" step="100" inputmode="decimal" value="' + esc(amt) + '" aria-label="Expected amount from ' + esc(m.name) + '"></span>' +
    '</div>';
  }
  function customRow(name, amount) {
    customSeq++;
    return '<div class="grant-pick grant-pick--custom" data-custom="' + customSeq + '">' +
      '<input class="text-input" type="text" maxlength="120" placeholder="Grant name" value="' + esc(name || "Hypothetical grant") + '" aria-label="Grant name">' +
      '<span class="money-input"><span aria-hidden="true">$</span><input type="number" min="1" step="100" inputmode="decimal" value="' + esc(amount || "") + '" aria-label="Grant amount"></span>' +
      '<button type="button" class="icon-button" data-remove aria-label="Remove this grant">&times;</button>' +
    '</div>';
  }

  if (matches.length) {
    $("al-grant-list").innerHTML = matches.map(grantRow).join("");
  } else {
    $("al-no-results").hidden = false;
    $("al-custom-list").insertAdjacentHTML("beforeend", customRow("Hypothetical grant", 10000));
  }
  $("al-add-custom").addEventListener("click", function () {
    $("al-custom-list").insertAdjacentHTML("beforeend", customRow("", ""));
    var rows = $("al-custom-list").querySelectorAll(".grant-pick");
    rows[rows.length - 1].querySelector("input").focus();
  });
  form.addEventListener("click", function (ev) {
    var rm = ev.target.closest("[data-remove]");
    if (rm) { rm.closest(".grant-pick").remove(); save(); }
  });

  // Pre-fill the business answers from Stage 1 (the owner can change them).
  if (stage1 && stage1.answers) {
    var s1 = stage1.answers.sector;
    if (s1) $("al-sector").value = CFG.sectors[s1] ? s1 : "other";
    if (stage1.answers.fte) $("al-employees").value = stage1.answers.fte;
  }

  // ---------- collect / restore ----------
  function collect() {
    var spending = {};
    form.querySelectorAll("[data-bucket]").forEach(function (i) { spending[i.dataset.bucket] = i.value.trim(); });
    var grants = [];
    form.querySelectorAll("#al-grant-list .grant-pick").forEach(function (row) {
      if (row.querySelector("[data-pick]").checked) {
        grants.push({ id: row.dataset.id, amount: row.querySelector('input[type="number"]').value });
      }
    });
    form.querySelectorAll("#al-custom-list .grant-pick").forEach(function (row) {
      var amount = row.querySelector('input[type="number"]').value;
      if (amount) grants.push({ name: row.querySelector('input[type="text"]').value, amount: amount });
    });
    return {
      sector: $("al-sector").value, employees: $("al-employees").value, grants: grants, spending: spending,
      from_books: radio("from_books") === "books", revenue_trend: radio("revenue_trend"),
      profit_status: radio("profit_status"), deliberate: deliberate,
      learn: !!($("al-learn") && $("al-learn").checked)
    };
  }
  function save() {
    var picks = {};
    form.querySelectorAll("#al-grant-list .grant-pick").forEach(function (row) {
      picks[row.dataset.id] = { on: row.querySelector("[data-pick]").checked, amount: row.querySelector('input[type="number"]').value };
    });
    var customs = [];
    form.querySelectorAll("#al-custom-list .grant-pick").forEach(function (row) {
      customs.push({ name: row.querySelector('input[type="text"]').value, amount: row.querySelector('input[type="number"]').value });
    });
    var p = collect();
    write(PLAN_KEY, { sector: p.sector, employees: p.employees, spending: p.spending, books: radio("from_books"),
      trend: p.revenue_trend, profit: p.profit_status, picks: picks, customs: customs, learn: p.learn });
  }
  function restore() {
    var s = read(PLAN_KEY);
    if (!s) return;
    if (s.sector) $("al-sector").value = s.sector;
    if (s.employees) $("al-employees").value = s.employees;
    form.querySelectorAll("[data-bucket]").forEach(function (i) { i.value = (s.spending || {})[i.dataset.bucket] || ""; });
    [["from_books", s.books], ["revenue_trend", s.trend], ["profit_status", s.profit]].forEach(function (pair) {
      var el = pair[1] && form.querySelector('input[name="' + pair[0] + '"][value="' + CSS.escape(pair[1]) + '"]');
      if (el) el.checked = true;
    });
    form.querySelectorAll("#al-grant-list .grant-pick").forEach(function (row) {
      var pk = (s.picks || {})[row.dataset.id];
      if (pk) { row.querySelector("[data-pick]").checked = pk.on; if (pk.amount) row.querySelector('input[type="number"]').value = pk.amount; }
    });
    if (s.customs) {
      $("al-custom-list").innerHTML = s.customs.map(function (c) { return customRow(c.name, c.amount); }).join("");
    }
    if ($("al-learn")) $("al-learn").checked = !!s.learn;
  }
  restore();

  // ---------- answers kept on the account (from origin/main) ----------
  // A fresh tab with nothing in sessionStorage picks up the answers saved on the account.
  if (window.SFAuth) window.SFAuth.ready.then(function (api) {
    if (!api || !api.user) return;
    api.touch("allocator");
    if (read(PLAN_KEY)) return;
    api.loadAnswers("allocator").then(function (answers) {
      if (!answers || read(PLAN_KEY)) return;
      write(PLAN_KEY, answers);
      restore();
      updateTotal();
    });
  });
  function saveToAccount() {
    var state = read(PLAN_KEY);
    if (state && window.SFAuth) window.SFAuth.ready.then(function (api) { if (api && api.user) api.saveAnswers("allocator", state); });
  }

  function updateTotal() {
    var total = 0, any = false;
    form.querySelectorAll("[data-bucket]").forEach(function (i) { var v = Number(i.value); if (i.value !== "" && isFinite(v)) { total += v; any = true; } });
    $("al-spend-total").textContent = any ? "Total entered: " + money(total) : "";
  }
  updateTotal();

  form.addEventListener("input", function (ev) {
    var q = ev.target.closest(".question-block, .spend-grid");
    if (q) q.classList.remove("has-error");
    if (ev.target.matches('#al-grant-list input[type="number"]')) {
      var box = ev.target.closest(".grant-pick").querySelector("[data-pick]");
      if (ev.target.value) box.checked = true;
    }
    if (ev.target.matches("[data-bucket]")) { deliberate = []; updateTotal(); }
    save();
  });
  form.addEventListener("change", save);

  // ---------- errors ----------
  function showErrors(list) {
    form.querySelectorAll(".has-error").forEach(function (el) { el.classList.remove("has-error"); });
    $("al-error-list").innerHTML = list.map(function (e) {
      var q = e.field && $("q-" + e.field); if (q) q.classList.add("has-error");
      return "<li>" + esc(e.message) + "</li>";
    }).join("");
    var box = $("al-errors"); box.hidden = false;
    box.classList.remove("shake"); void box.offsetWidth; box.classList.add("shake");
    window.scrollTo({ top: Math.max(0, box.getBoundingClientRect().top + window.scrollY - 120), behavior: reduceMotion ? "auto" : "smooth" });
    box.focus({ preventScroll: true });
  }
  function validate(p) {
    var e = [];
    if (!p.sector) e.push({ field: "sector", message: "Choose the industry that best describes the business." });
    if (!(Number(p.employees) >= 1)) e.push({ field: "employees", message: "Enter the number of people working in the business, at least one." });
    if (!p.grants.length) e.push({ field: "grants", message: "Choose at least one grant, or enter a hypothetical amount." });
    p.grants.forEach(function (g) { if (!(Number(g.amount) > 0)) e.push({ field: "grants", message: "Each chosen grant needs an amount above $0." }); });
    return e;
  }

  // ---------- submit ----------
  function submit(ev) {
    if (ev) ev.preventDefault();
    var p = collect();
    var errs = validate(p);
    if (errs.length) { showErrors(errs); return; }
    $("al-errors").hidden = true;
    var btn = $("al-go"); btn.disabled = true; form.classList.add("is-busy");
    fetch("/api/allocate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(p) })
      .then(function (r) {
        if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent("/allocate"); throw new Error("signed out"); }
        return r.json().then(function (d) { return { status: r.status, data: d }; });
      })
      .then(function (res) {
        if (res.data.errors) { showErrors(res.data.errors); return; }
        render(res.data);
        if (res.data.kind === "recommendation") { save(); saveToAccount(); }
      })
      .catch(function (e) { if (e.message !== "signed out") showErrors([{ message: "The plan could not be built. Check your connection and try again." }]); })
      .then(function () { btn.disabled = false; form.classList.remove("is-busy"); });
  }
  form.addEventListener("submit", submit);
  $("al-reset").addEventListener("click", function () {
    form.reset(); deliberate = [];
    var s = store(); if (s) try { s.removeItem(PLAN_KEY); } catch (e) { /* ignore */ }
    $("al-result").hidden = true; updateTotal();
  });

  // ---------- results ----------
  var FIRMNESS = {
    firm: ["Firm", "This holds even if your figures are a little off."],
    likely: ["Likely", "This holds for most small changes to your figures."],
    uncertain: ["Uncertain", "Small changes to your figures could change this line."],
    generic: ["Typical split", "Based on the industry average, because no spending was entered."]
  };

  function showResult(html) {
    var el = $("al-result");
    el.innerHTML = html; el.hidden = false;
    el.classList.remove("view-enter"); void el.offsetWidth; if (!reduceMotion) el.classList.add("view-enter");
    window.scrollTo({ top: Math.max(0, el.getBoundingClientRect().top + window.scrollY - 90), behavior: reduceMotion ? "auto" : "smooth" });
    el.focus({ preventScroll: true });
  }

  function render(d) {
    if (d.kind === "rejected") {
      showResult('<div class="error-summary"><p class="error-summary-heading">These figures need another look</p><ul class="error-summary-list">' +
        d.reasons.map(function (r) { return "<li>" + esc(r) + "</li>"; }).join("") + "</ul></div>");
      return;
    }
    if (d.kind === "confirm") {
      showResult('<div class="confirm-card"><p class="eyebrow eyebrow-dark">Before we build the plan</p>' +
        '<h2 class="display-sm">Is this right?</h2><p class="hint-text">These figures are unusual for your industry. If they are correct and deliberate, confirm them; otherwise fix the amounts above.</p>' +
        d.flags.map(function (f) {
          return '<label class="option-card confirm-flag"><input type="checkbox" data-confirm="' + esc(f.category) + '">' +
            '<span class="indicator indicator--checkbox" aria-hidden="true"></span>' +
            '<span class="option-card-label"><strong>' + esc(f.label) + ".</strong> " + esc(f.message) + "</span></label>";
        }).join("") +
        '<div class="step-nav"><span></span><button type="button" class="submit-button" id="al-confirm">Confirm and build plan</button></div></div>');
      $("al-confirm").addEventListener("click", function () {
        var boxes = Array.prototype.slice.call(document.querySelectorAll("[data-confirm]"));
        if (!boxes.every(function (b) { return b.checked; })) {
          showErrors([{ field: "spending", message: "Confirm each flagged figure, or change it in the spending section." }]);
          return;
        }
        deliberate = boxes.map(function (b) { return b.dataset.confirm; });
        submit();
      });
      return;
    }
    renderPlan(d);
  }

  function renderPlan(d) {
    var lines = d.lines;
    var legend = lines.map(function (l) {
      return '<li><span class="swatch swatch--' + l.category + '" aria-hidden="true"></span>' + esc(l.label) + "</li>";
    }).join("");
    var segs = lines.filter(function (l) { return l.dollars > 0; }).map(function (l) {
      var label = l.share >= 0.09 ? '<span class="seg-label">' + pct(l.share) + "</span>" : "";
      return '<div class="seg seg--' + l.category + '" style="flex-grow:' + l.dollars + '" tabindex="0" data-tip="' +
        esc(l.label + ": " + money(l.dollars) + " (" + pct(l.share) + ")") + '" aria-label="' + esc(l.label + " " + money(l.dollars)) + '">' + label + "</div>";
    }).join("");
    var rows = lines.map(function (l, i) {
      var fm = FIRMNESS[l.firmness] || FIRMNESS.generic;
      var by = Object.keys(l.by_grant || {});
      var typical = d.typical[l.category];
      return '<article class="plan-line" style="--i:' + i + '">' +
        '<div class="plan-line-head"><span class="swatch swatch--' + l.category + '" aria-hidden="true"></span>' +
        '<h3>' + esc(l.label) + '</h3><span class="firm firm--' + esc(l.firmness) + '" title="' + esc(fm[1]) + '">' + esc(fm[0]) + "</span>" +
        '<span class="plan-dollars">' + money(l.dollars, true) + "</span></div>" +
        '<p class="plan-reason">' + esc(l.reason) + "</p>" +
        '<p class="plan-meta">Typical for ' + esc(d.sector_label) + ": " + pct(typical[0]) + " to " + pct(typical[1]) + " of spending" +
          (by.length ? " &middot; From: " + by.map(function (n) { return esc(n) + " " + money(l.by_grant[n]); }).join(", ") : "") + "</p>" +
      "</article>";
    }).join("");
    showResult(
      '<div class="plan-head"><p class="eyebrow eyebrow-dark">Your spending plan</p>' +
      '<h2 class="display">' + money(d.total) + ' of grant money</h2>' +
      '<p class="hint-text">' + (d.generic
        ? "No spending figures were entered, so this follows the usual split for " + esc(d.sector_label) + ". Add last year's spending for a plan aimed at your gaps."
        : "Aimed at the gaps between your spending and what " + esc(d.sector_label) + " businesses usually spend" +
          (d.learned ? ", learned from similar businesses that are doing well (" + esc(d.segment) + ")." : ".")) +
        (d.saved_for_learning ? " Your anonymous learning record was updated." : "") + "</p></div>" +
      '<figure class="plan-chart"><figcaption class="sr-only">Grant money by type of cost</figcaption>' +
      '<ul class="chart-legend">' + legend + "</ul>" +
      '<div class="seg-bar">' + segs + "</div></figure>" +
      '<div class="plan-lines">' + rows + "</div>" +
      '<p class="final-footnote">Firmness shows how much each line depends on the exact figures you entered. One-time grant money is kept away from ongoing wages; look for wage programs among your matches for payroll. ' +
      'This plan is guidance, not financial advice.</p>'
    );
    wireTips();
  }

  // ---------- hover tooltip for chart segments ----------
  var tip = $("al-tip");
  function wireTips() {
    document.querySelectorAll(".seg[data-tip]").forEach(function (seg) {
      function show() {
        tip.textContent = seg.dataset.tip; tip.hidden = false;
        var r = seg.getBoundingClientRect();
        var x = Math.min(window.innerWidth - tip.offsetWidth - 8, Math.max(8, r.left + r.width / 2 - tip.offsetWidth / 2));
        tip.style.left = x + "px"; tip.style.top = (r.top + window.scrollY - tip.offsetHeight - 10) + "px";
      }
      function hide() { tip.hidden = true; }
      seg.addEventListener("mouseenter", show); seg.addEventListener("focus", show);
      seg.addEventListener("mouseleave", hide); seg.addEventListener("blur", hide);
    });
  }
})();
