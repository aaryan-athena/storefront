/* Storefront assessment: 3-step wizard + results dashboard.
   Two views (form, results) switched by the URL hash so the back button works.
   The Python engine at /api/match does the matching. */
(function () {
  "use strict";

  var CFG = window.STOREFRONT || {};
  var L = CFG.labels || {};
  var FSA_RE = /^[KLMNP]\d[A-Z]$/;
  var STORE_KEY = "storefront.session.v1";
  var form = document.getElementById("sf-form");
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var lastResult = null;
  var step = 1;
  var STEP_FIELDS = {
    1: ["org_type", "sector", "fsa", "year_started", "fte", "revenue_band"],
    2: ["premises", "owns_building", "owner_age"],
    3: []
  };

  // ---------- helpers ----------
  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function cap(s) { s = String(s); return s.charAt(0).toUpperCase() + s.slice(1); }
  function radio(n) { var el = form.querySelector('input[name="' + n + '"]:checked'); return el ? el.value : ""; }
  function checked(n) {
    return Array.prototype.map.call(form.querySelectorAll('input[name="' + n + '"]:checked'), function (c) { return c.value; });
  }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
  function storage() { try { return window.sessionStorage; } catch (e) { return null; } }
  function stepOfField(f) { for (var s in STEP_FIELDS) if (STEP_FIELDS[s].indexOf(f) !== -1) return Number(s); return 1; }

  // ---------- form state ----------
  function collect() {
    return {
      org_type: radio("org_type"),
      sector: $("sector").value,
      fsa: $("fsa").value.trim().toUpperCase(),
      year_started: $("year_started").value.trim(),
      fte: $("fte").value.trim(),
      revenue_band: $("revenue_band").value,
      premises: radio("premises"),
      owns_building_choice: radio("owns_building"),
      owns_building: radio("owns_building") === "yes",
      owner_age: radio("owner_age"),
      student: $("student").checked,
      ownership: checked("ownership"),
      expenses: checked("expenses")
    };
  }
  function setChoice(n, v) {
    if (!v) return;
    var el = form.querySelector('input[name="' + n + '"][value="' + CSS.escape(v) + '"]');
    if (el) el.checked = true;
  }
  function restore(p) {
    if (!p) return;
    ["org_type", "premises", "owner_age"].forEach(function (n) { setChoice(n, p[n]); });
    setChoice("owns_building", p.owns_building_choice);
    ["sector", "fsa", "year_started", "fte", "revenue_band"].forEach(function (id) { if (p[id] != null) $(id).value = p[id]; });
    $("student").checked = !!p.student;
    (p.ownership || []).forEach(function (v) { setChoice("ownership", v); });
    (p.expenses || []).forEach(function (v) { setChoice("expenses", v); });
  }
  function save() {
    var s = storage(); if (!s) return;
    try { s.setItem(STORE_KEY, JSON.stringify({ answers: collect(), result: lastResult, step: step })); } catch (e) { /* ignore */ }
  }
  function load() {
    var s = storage(); if (!s) return null;
    try { return JSON.parse(s.getItem(STORE_KEY) || "null"); } catch (e) { return null; }
  }

  // ---------- progress ----------
  var TOTAL = 10;
  function answeredCount() {
    var p = collect(), n = 0;
    if (p.org_type) n++;
    if (p.sector) n++;
    if (FSA_RE.test(p.fsa)) n++;
    if (p.year_started) n++;
    if (Number(p.fte) >= 1) n++;
    if (p.revenue_band) n++;
    if (p.premises) n++;
    if (p.owns_building_choice) n++;
    if (p.owner_age) n++;
    if (p.expenses.length) n++;
    return n;
  }
  function updateProgress() {
    var n = answeredCount();
    $("sf-progress-fill").style.width = Math.round((n / TOTAL) * 100) + "%";
    $("sf-progress").setAttribute("aria-valuenow", n);
    $("sf-progress-text").textContent = n + " of " + TOTAL + " questions answered";
  }

  // ---------- wizard ----------
  function stepComplete(s) { return validate(collect(), s).length === 0; }
  function renderStepper() {
    document.querySelectorAll("[data-step-ind]").forEach(function (li) {
      var s = Number(li.getAttribute("data-step-ind"));
      li.classList.toggle("is-current", s === step);
      li.classList.toggle("is-done", s < step || (s !== step && s < 3 && stepComplete(s)));
      var btn = li.querySelector("button");
      if (s === step) btn.setAttribute("aria-current", "step"); else btn.removeAttribute("aria-current");
    });
    $("sf-stepper").style.setProperty("--fill-n", (step - 1) / 2);
  }
  function goStep(n, dir) {
    if (n === step) return;
    var from = form.querySelector('.wizard-step[data-step="' + step + '"]');
    var to = form.querySelector('.wizard-step[data-step="' + n + '"]');
    from.hidden = true;
    to.hidden = false;
    to.classList.remove("enter-fwd", "enter-back");
    if (!reduceMotion) { void to.offsetWidth; to.classList.add(dir === "back" ? "enter-back" : "enter-fwd"); }
    step = n;
    if (n === 3) renderReview();
    renderStepper();
    save();
    var top = $("main").getBoundingClientRect().top + window.scrollY - 140;
    window.scrollTo({ top: Math.max(0, top), behavior: reduceMotion ? "auto" : "smooth" });
    var first = to.querySelector("input, select");
    if (first) setTimeout(function () { first.focus({ preventScroll: true }); }, 50);
  }
  function tryAdvance() {
    var errs = validate(collect(), step);
    if (errs.length) { showErrors(errs); return; }
    clearErrors();
    goStep(step + 1, "fwd");
  }

  function renderReview() {
    var p = collect();
    function row(label, value, s) {
      return '<div class="review-row"><dt>' + esc(label) + "</dt><dd>" + esc(value || "Not answered") +
        '</dd><button type="button" class="review-edit" data-goto="' + s + '">Edit</button></div>';
    }
    var age = L.owner_age && L.owner_age[p.owner_age];
    $("sf-review").innerHTML =
      '<p class="review-title">Your answers so far</p><dl>' +
      row("Business", [L.org_type[p.org_type], L.sector[p.sector]].filter(Boolean).join(" · "), 1) +
      row("Location", p.fsa + ($("fsa-feedback").dataset.place ? " · " + $("fsa-feedback").dataset.place : ""), 1) +
      row("Size", (p.fte ? plural(Number(p.fte), "person", "people") : "") + (p.year_started ? " · since " + p.year_started : "") +
        (p.revenue_band ? " · " + L.revenue_band[p.revenue_band] : ""), 1) +
      row("Premises", [L.premises[p.premises], p.owns_building_choice ? (p.owns_building ? "owns the building" : "does not own the building") : ""].filter(Boolean).join(" · "), 2) +
      row("Owner", [age ? "Aged " + age.toLowerCase() : "", p.student ? "student" : "", p.ownership.length ? plural(p.ownership.length, "ownership characteristic", "ownership characteristics") : ""].filter(Boolean).join(" · "), 2) +
      "</dl>";
  }

  // ---------- live postal-code lookup ----------
  var fsaTimer = null, fsaSeq = 0;
  var OK_ICON = '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3 8.5L6.5 12L13 4" stroke="#00693E" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  function fsaFeedback(kind, text) {
    var el = $("fsa-feedback");
    el.dataset.place = kind === "ok" ? text : "";
    if (!kind) { el.hidden = true; el.innerHTML = ""; return; }
    el.hidden = false;
    el.className = "postal-feedback " + (kind === "ok" ? "is-ok" : "is-bad");
    el.innerHTML = (kind === "ok" ? OK_ICON : "") + "<span>" + esc(text) + "</span>";
  }
  function lookupFsa() {
    var code = $("fsa").value.trim().toUpperCase();
    clearTimeout(fsaTimer);
    if (code.length < 3) { fsaFeedback(null); return; }
    if (!FSA_RE.test(code)) { fsaFeedback("bad", "Enter the first three characters of an Ontario postal code, for example M5V or K1A."); return; }
    var seq = ++fsaSeq;
    fsaTimer = setTimeout(function () {
      fetch("/api/fsa/" + encodeURIComponent(code))
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (seq !== fsaSeq) return;
          if (d.valid) fsaFeedback("ok", d.community + ", " + d.region + (d.rural ? " (rural area)" : ""));
          else fsaFeedback("bad", d.message);
        })
        .catch(function () { if (seq === fsaSeq) fsaFeedback(null); });
    }, 200);
  }

  // ---------- validation ----------
  var FOCUS_TARGET = {
    org_type: 'input[name="org_type"]', premises: 'input[name="premises"]',
    owns_building: 'input[name="owns_building"]', owner_age: 'input[name="owner_age"]'
  };
  function clearErrors() {
    form.querySelectorAll(".has-error").forEach(function (el) { el.classList.remove("has-error"); });
    $("sf-errors").hidden = true;
  }
  function showErrors(list) {
    clearErrors();
    var firstStep = null;
    list.forEach(function (e) { if (e.field) { var s = stepOfField(e.field); if (firstStep === null || s < firstStep) firstStep = s; } });
    if (firstStep !== null && firstStep !== step) goStep(firstStep, firstStep < step ? "back" : "fwd");
    $("sf-error-list").innerHTML = list.map(function (e) {
      if (e.field) { var q = $("q-" + e.field); if (q) q.classList.add("has-error"); }
      return "<li>" + (e.field ? '<a href="#q-' + esc(e.field) + '" data-field="' + esc(e.field) + '">' + esc(e.message) + "</a>" : esc(e.message)) + "</li>";
    }).join("");
    var box = $("sf-errors");
    box.hidden = false;
    box.classList.remove("shake"); void box.offsetWidth; box.classList.add("shake");
    var top = box.getBoundingClientRect().top + window.scrollY - 120;
    window.scrollTo({ top: Math.max(0, top), behavior: reduceMotion ? "auto" : "smooth" });
    box.focus({ preventScroll: true });
  }
  function validate(p, onlyStep) {
    var e = [];
    function miss(field, message) {
      if (!onlyStep || STEP_FIELDS[onlyStep].indexOf(field) !== -1) e.push({ field: field, message: message });
    }
    if (!p.org_type) miss("org_type", "Select the legal structure.");
    if (!p.sector) miss("sector", "Select the principal activity.");
    if (!FSA_RE.test(p.fsa)) miss("fsa", "Enter the first three characters of an Ontario postal code, for example M5V.");
    var y = Number(p.year_started);
    if (!p.year_started) miss("year_started", "Enter the year the business commenced operations.");
    else if (!Number.isInteger(y) || y < 1800 || y > CFG.currentYear) miss("year_started", "The year the business started must be between 1800 and " + CFG.currentYear + ".");
    if (p.fte === "" || !(Number(p.fte) >= 1)) miss("fte", "Enter the number of people working in the business, counting the owner. This must be at least one.");
    if (!p.revenue_band) miss("revenue_band", "Select the approximate annual revenue.");
    if (!p.premises) miss("premises", "Select the type of premises.");
    if (!p.owns_building_choice) miss("owns_building", "Indicate whether the business owns its building.");
    if (!p.owner_age) miss("owner_age", "Select the age of the principal owner.");
    return e;
  }

  // ---------- submit ----------
  function setBusy(on) {
    var btn = $("sf-go");
    btn.disabled = on;
    btn.textContent = on ? "Checking " + CFG.programCount + " programs" : "Assess eligibility";
    form.classList.toggle("is-busy", on);
  }
  function submit(ev) {
    ev.preventDefault();
    var p = collect();
    var errs = validate(p);
    if (errs.length) { showErrors(errs); return; }
    clearErrors();
    setBusy(true);
    var body = Object.assign({}, p); delete body.owns_building_choice;
    var started = Date.now();
    fetch("/api/match", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) {
        if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent("/assess"); throw new Error("signed out"); }
        return r.json().then(function (d) { return { status: r.status, data: d }; });
      })
      .then(function (res) {
        if (res.data && res.data.errors) { showErrors(res.data.errors); return; }
        if (res.status !== 200) throw new Error("HTTP " + res.status);
        lastResult = res.data;
        save();
        // Signed in: keep these answers on the account so coming back does not mean starting over.
        if (window.SFAuth) window.SFAuth.ready.then(function (api) { if (api && api.user) api.saveAnswers("register", p); });
        // A brief, deliberate pause so the transition reads as "checking", not as a glitch.
        var wait = reduceMotion ? 0 : Math.max(0, 450 - (Date.now() - started));
        return new Promise(function (resolve) { setTimeout(resolve, wait); }).then(function () {
          renderResults(lastResult);
          go("results");
        });
      })
      .catch(function () {
        showErrors([{ message: "The assessment could not be completed. Check your connection and try again." }]);
      })
      .then(function () { setBusy(false); });
  }

  // ---------- results ----------
  var CHECK = $("tpl-check-icon").innerHTML;
  var GROUPS = [
    { key: "grant", title: "Grants, credits and rebates" },
    { key: "contest", title: "Contests and awards" },
    { key: "public_loan", title: "Public loans" },
    { key: "private_loan", title: "Private loans" }
  ];
  var ACCEPTING = { open: 1, rolling: 1, filing: 1 };

  function tags(m) {
    var t = '<span class="status-tag tag-' + esc(m.status) + '">' + esc(m.status_text) + "</span>";
    if (m.is_loan) t += '<span class="status-tag tag-loan">' + (m.is_private ? "Private loan" : "Loan") + ": repayable</span>";
    if (m.is_equity) t += '<span class="status-tag tag-loan">Equity: investors take shares</span>';
    if (m.is_contest) t += '<span class="status-tag tag-contest">Contest: competitive</span>';
    return t;
  }
  function programHtml(m, i) {
    var why = m.why.map(function (w) { return "<li>" + CHECK + "<span>" + esc(cap(w)) + "</span></li>"; }).join("");
    var checks = m.check_first.length
      ? '<span class="mini-label">Confirm before applying</span><div class="checklist-box"><ul>' +
        m.check_first.map(function (c) { return "<li>" + esc(c) + "</li>"; }).join("") + "</ul></div>"
      : "";
    var kind = m.is_loan ? "loan" : "grant";
    return '<article class="program-entry program-card" style="--i:' + Math.min(i, 8) + '" data-kind="' + kind + '" data-accepting="' + (ACCEPTING[m.status] ? 1 : 0) + '">' +
      '<div class="entry-tags-row">' + tags(m) + "</div>" +
      '<h3><a class="program-name" href="' + esc(m.url) + '" target="_blank" rel="noopener">' + esc(m.name) + "</a></h3>" +
      '<span class="print-url">' + esc(m.url) + "</span>" +
      '<p class="funding-body">' + esc(m.body) + "</p>" +
      '<div class="value-strip"><div><span class="fact-label">Value</span><strong>' + esc(m.amount_text) + '</strong></div>' +
        '<div><span class="fact-label">Effort</span><strong>~' + esc(m.effort_hours) + ' hrs</strong></div></div>' +
      (why ? '<div class="matches-section"><span class="mini-label">Why it matches</span><ul class="matches-list">' + why + "</ul></div>" : "") +
      '<div class="facts-grid">' +
        '<div class="fact-item"><span class="fact-label">Instrument</span><span class="fact-value">' + esc(m.instrument) + "</span></div>" +
        '<div class="fact-item"><span class="fact-label">Process</span><span class="fact-value">' + esc(m.how_you_get_it) + "</span></div>" +
      "</div>" + checks +
      '<a class="program-external-link" href="' + esc(m.url) + '" target="_blank" rel="noopener">Visit the program page <span aria-hidden="true">&#8599;</span><span class="sr-only"> (opens in a new tab)</span></a>' +
    "</article>";
  }
  function section(title, items, extraClass) {
    return '<section class="result-group ' + (extraClass || "") + '"><div class="section-heading-wrap"><h2 class="section-heading">' + esc(title) +
      ' <span class="group-count">' + items.length + "</span></h2></div>" + items.map(programHtml).join("") + "</section>";
  }
  function tile(n, label, mod) {
    return '<div class="tile ' + (mod || "") + '"><span class="tile-num" data-count="' + n + '">' + n + '</span><span class="tile-label">' + esc(label) + "</span></div>";
  }

  function renderResults(d) {
    var n = d.open.length, c = d.closed.length;
    var byGroup = {};
    GROUPS.forEach(function (g) { byGroup[g.key] = d.open.filter(function (m) { return m.group === g.key; }); });

    $("sf-count").innerHTML = n === 0 ? "No eligible programs"
      : '<span data-count="' + n + '">' + n + "</span> eligible program" + (n === 1 ? "" : "s");
    $("sf-sub").textContent = n === 0
      ? "None of the " + d.checked + " programs reviewed is consistent with the answers provided." +
        (c ? " " + plural(c, "program matches", "programs match") + " but " + (c === 1 ? "is" : "are") + " closed at present." : "")
      : "Grants, credits and rebates are listed first, then contests, then public loans, then private loans, each ordered by estimated value relative to the effort of applying." +
        (c ? " A further " + plural(c, "program is", "programs are") + " consistent with the answers but closed at present." : "");
    $("sf-loc").textContent = "Postal code " + d.fsa + " was read as " + d.community + ", " + d.region + (d.rural ? " (rural area)." : ".");

    $("sf-tiles").innerHTML = n === 0 && c === 0 ? "" :
      tile(byGroup.grant.length + byGroup.contest.length, "Grants, credits & awards", "tile--gold") +
      tile(byGroup.public_loan.length, "Public loans") +
      tile(byGroup.private_loan.length, "Private loans") +
      tile(c, "Fit, but closed now", "tile--muted");
    $("sf-filters").hidden = n < 2;

    var html = "";
    if (n === 0) {
      html = '<div class="empty-state"><div class="empty-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg></div>' +
        '<p class="empty-copy">The most common cause is that the expenditure categories selected do not correspond to what programs fund. ' +
        '<a href="#" data-route="form">Revise the answers</a> to include further categories, or return when plans are more settled.</p></div>';
    } else {
      GROUPS.forEach(function (g) { if (byGroup[g.key].length) html += section(g.title, byGroup[g.key]); });
    }
    if (c) html += section("Consistent with the answers, but closed at present", d.closed, "result-group--closed");
    // The "plan the spending" call to action is static in assess.html (from origin/main).
    $("sf-results-body").innerHTML = html;
    setFilter("all");

    $("sf-footer").innerHTML = esc(d.checked + " programs were reviewed." +
      (n ? " The order is an estimate: the amount a program typically provides, multiplied by the proportion of applications that succeed, divided by the hours required to apply." : "") +
      " Open and closed status was worked out from each program's saved intake dates as of " + d.checked_at + " (Ontario time).") +
      ' <a class="inline-link" href="' + esc(CFG.methodologyUrl) + '">How programs are ranked</a>';
  }

  function setFilter(f) {
    document.querySelectorAll("[data-rfilter]").forEach(function (b) {
      var on = b.getAttribute("data-rfilter") === f;
      b.classList.toggle("is-on", on); b.setAttribute("aria-pressed", on);
    });
    document.querySelectorAll(".result-group").forEach(function (g) {
      var closedGroup = g.classList.contains("result-group--closed");
      var visible = 0;
      g.querySelectorAll(".program-card").forEach(function (card) {
        var ok = f === "all" ||
          (f === "accepting" && card.dataset.accepting === "1" && !closedGroup) ||
          (f === "grant" && card.dataset.kind === "grant") ||
          (f === "loan" && card.dataset.kind === "loan");
        card.hidden = !ok;
        if (ok) visible++;
      });
      g.hidden = visible === 0;
    });
  }

  // ---------- views / routing ----------
  var views = document.querySelectorAll("[data-view]");
  function current() {
    var h = location.hash.replace(/^#\/?/, "");
    return h === "results" && lastResult ? "results" : "form";
  }
  function show(name) {
    views.forEach(function (v) {
      var on = v.getAttribute("data-view") === name;
      v.hidden = !on;
      if (on && !reduceMotion) { v.classList.remove("view-enter"); void v.offsetWidth; v.classList.add("view-enter"); }
    });
    document.title = name === "results" ? $("sf-count").textContent + " · Storefront" : "Eligibility assessment · Storefront";
    window.scrollTo(0, 0);
    if (name === "results") {
      $("sf-count").focus({ preventScroll: true });
      if (window.SF && window.SF.countUp) window.SF.countUp(document.querySelector('[data-view="results"]'));
    }
  }
  function go(name) {
    var target = name === "results" ? "#results" : location.pathname;
    if ((name === "results") === (location.hash === "#results")) { show(current()); return; }
    history.pushState(null, "", target);
    show(current());
  }

  document.addEventListener("click", function (ev) {
    var a = ev.target.closest("[data-route]");
    if (a) { ev.preventDefault(); go(a.getAttribute("data-route")); return; }
    var g = ev.target.closest("[data-goto]");
    if (g) { var n = Number(g.getAttribute("data-goto")); goStep(n, n < step ? "back" : "fwd"); return; }
    if (ev.target.closest("[data-next]")) { tryAdvance(); return; }
    if (ev.target.closest("[data-prev]")) { clearErrors(); goStep(step - 1, "back"); return; }
    var rf = ev.target.closest("[data-rfilter]");
    if (rf) { setFilter(rf.getAttribute("data-rfilter")); return; }
    var link = ev.target.closest("#sf-error-list a[data-field]");
    if (link) {
      ev.preventDefault();
      var f = link.getAttribute("data-field");
      var q = $("q-" + f);
      var target = FOCUS_TARGET[f] ? form.querySelector(FOCUS_TARGET[f]) : $(f);
      if (q) q.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "center" });
      if (target) target.focus({ preventScroll: true });
    }
  });
  window.addEventListener("popstate", function () { show(current()); });

  // Enter in a text field advances the wizard rather than submitting early.
  form.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter" && ev.target.tagName === "INPUT" && step < 3) { ev.preventDefault(); tryAdvance(); }
  });

  // ---------- wire up ----------
  function onEdit(ev) {
    var q = ev.target.closest(".question-block");
    if (q) q.classList.remove("has-error");
    if (ev.target.id === "fsa") lookupFsa();
    updateProgress();
    renderStepper();
    save();
  }
  form.addEventListener("input", onEdit);
  form.addEventListener("change", onEdit);
  form.addEventListener("submit", submit);
  $("fsa").addEventListener("input", function () {
    var el = $("fsa");
    el.value = el.value.toUpperCase().replace(/[^A-Z0-9]/g, "");
  });
  $("sf-print").addEventListener("click", function () { window.print(); });
  $("sf-reset").addEventListener("click", function () {
    form.reset();
    lastResult = null;
    clearErrors();
    fsaFeedback(null);
    var s = storage(); if (s) try { s.removeItem(STORE_KEY); } catch (e) { /* ignore */ }
    goStep(1, "back");
    updateProgress();
    renderStepper();
  });

  var saved = load();
  if (saved) {
    restore(saved.answers);
    if (saved.result) { lastResult = saved.result; renderResults(lastResult); }
    if ($("fsa").value) lookupFsa();
    if (saved.step && saved.step !== 1) {
      form.querySelector('.wizard-step[data-step="1"]').hidden = true;
      form.querySelector('.wizard-step[data-step="' + saved.step + '"]').hidden = false;
      step = saved.step;
      if (step === 3) renderReview();
    }
  }
  updateProgress();
  renderStepper();
  show(current());

  // ---------- account (optional) ----------
  if (window.SFAuth) window.SFAuth.ready.then(function (api) {
    if (!api || !api.user) return;
    api.touch("register");
    if (saved) return;  // this tab already has answers
    api.loadAnswers("register").then(function (answers) {
      if (!answers || load()) return;  // nothing saved, or the owner started typing meanwhile
      restore(answers);
      if ($("fsa").value) lookupFsa();
      updateProgress();
      renderStepper();
      save();
    });
  });
})();
