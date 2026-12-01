/* Storefront admin panel: list, edit, create, hide and delete programs; seed Firestore. */
(function () {
  "use strict";
  var state = { grants: [], source: "", writable: false, filter: "all", editing: null, creating: false };
  var form = document.getElementById("ad-form");

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function api(method, url, body) {
    return fetch(url, {
      method: method, credentials: "same-origin",
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined
    }).then(function (r) {
      if (r.status === 401) { location.href = "/login?next=/admin"; throw new Error("signed out"); }
      return r.json().catch(function () { return {}; }).then(function (d) { d._status = r.status; return d; });
    });
  }
  var toastTimer;
  function toast(msg, bad) {
    var t = $("ad-toast");
    t.textContent = msg; t.className = "toast" + (bad ? " toast--bad" : ""); t.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { t.hidden = true; }, 4200);
  }
  function fmtWhen(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    return isNaN(d) ? iso : d.toLocaleDateString("en-CA", { year: "numeric", month: "short", day: "numeric" });
  }

  // ---------- load + status ----------
  function load() {
    return api("GET", "/api/admin/grants").then(function (d) {
      state.grants = d.grants || []; state.source = d.source; state.writable = d.writable;
      renderStatus(d); renderRows();
      var levels = {}; state.grants.forEach(function (g) { levels[g.level] = 1; });
      $("ad-levels").innerHTML = Object.keys(levels).sort().map(function (l) { return '<option value="' + esc(l) + '">'; }).join("");
    });
  }
  function renderStatus(d) {
    var m = d.meta || {}, active = state.grants.filter(function (g) { return g.active !== false; }).length;
    var open = state.grants.filter(function (g) { return g.active !== false && g.live_status === "open"; }).length;
    var dated = state.grants.filter(function (g) { return g.dates && (g.dates.windows || g.dates.deadlines); }).length;
    var src = d.source === "firestore"
      ? '<span class="dot dot--ok"></span> Live data from <strong>Firestore</strong>' + (m.seeded_at ? " &middot; seeded " + esc(fmtWhen(m.seeded_at)) + " by " + esc(m.seeded_by || "") : "")
      : !d.firestore_configured
        ? '<span class="dot dot--bad"></span> Firestore isn\'t configured. The platform is running on the bundled data (read-only). Add the Firebase settings to <code>.env</code>.'
        : '<span class="dot dot--warn"></span> Firestore is empty. The platform is running on the bundled data. <strong>Seed Firestore</strong> to start editing.';
    if (m.error && d.firestore_configured) src += '<br><span class="admin-err">' + esc(m.error) + "</span>";
    $("ad-status").innerHTML =
      '<p class="admin-status-line">' + src + "</p>" +
      '<div class="admin-kpis">' +
        kpi(state.grants.length, "programs") + kpi(active, "visible") + kpi(open, "open now") + kpi(dated, "with intake dates") +
      "</div>";
    $("ad-bundled-count").textContent = d.source === "bundled" ? state.grants.length + " programs" : "every bundled program";
    $("ad-seed").disabled = !d.firestore_configured;
    $("ad-new").disabled = !state.writable;
    $("ad-new").title = state.writable ? "" : "Seed Firestore first";
  }
  function kpi(n, label) { return '<div class="tile"><span class="tile-num">' + n + '</span><span class="tile-label">' + esc(label) + "</span></div>"; }

  // ---------- table ----------
  var STATUS_CLASS = { open: "tag-open", rolling: "tag-rolling", filing: "tag-filing", closed: "tag-closed", unknown: "tag-unknown" };
  function matches(g, q) {
    if (q && (g.name + " " + g.id + " " + g.body).toLowerCase().indexOf(q) === -1) return false;
    switch (state.filter) {
      case "open": return g.live_status === "open";
      case "dated": return !!(g.dates && (g.dates.windows || g.dates.deadlines));
      case "closed": return g.live_status === "closed";
      case "hidden": return g.active === false;
      default: return true;
    }
  }
  function renderRows() {
    var q = $("ad-q").value.trim().toLowerCase();
    var list = state.grants.filter(function (g) { return matches(g, q); });
    $("ad-count").textContent = list.length;
    $("ad-rows").innerHTML = list.map(function (g) {
      return '<tr data-id="' + esc(g.id) + '" tabindex="0" class="' + (g.active === false ? "is-hidden" : "") + '">' +
        '<td><span class="row-name">' + esc(g.name) + '</span><span class="row-sub">' + esc(g.id) + " &middot; " + esc(g.body) + "</span></td>" +
        "<td>" + esc(g.level) + "</td>" +
        '<td><span class="status-tag ' + (STATUS_CLASS[g.live_status] || "tag-unknown") + '" title="' + esc(g.live_status_text) + '">' + esc(g.live_status) + "</span>" +
          (g.active === false ? ' <span class="soft-tag">hidden</span>' : "") + "</td>" +
        "<td>" + esc(g.intake_summary || "—") + "</td>" +
        '<td><span class="row-sub">' + esc(fmtWhen(g.updated_at)) + "</span></td></tr>";
    }).join("") || '<tr><td colspan="5" class="empty-row">No programs match.</td></tr>';
  }
  $("ad-q").addEventListener("input", renderRows);
  document.querySelectorAll("[data-af]").forEach(function (b) {
    b.addEventListener("click", function () {
      state.filter = b.dataset.af;
      document.querySelectorAll("[data-af]").forEach(function (x) { var on = x === b; x.classList.toggle("is-on", on); x.setAttribute("aria-pressed", on); });
      renderRows();
    });
  });
  $("ad-rows").addEventListener("click", function (ev) { var tr = ev.target.closest("tr[data-id]"); if (tr) open(tr.dataset.id); });
  $("ad-rows").addEventListener("keydown", function (ev) {
    if (ev.key === "Enter") { var tr = ev.target.closest("tr[data-id]"); if (tr) open(tr.dataset.id); }
  });

  // ---------- intake windows editor ----------
  function splitIso(v) {
    if (!v) return ["", ""];
    var p = String(v).split("T");
    return [p[0], (p[1] || "").slice(0, 5)];
  }
  function windowRow(w) {
    var o = splitIso(w && w.opens), c = splitIso(w && w.closes);
    return '<div class="window-row">' +
      '<div class="wr-line"><span class="wl">Opens</span><input type="date" class="text-input" data-w="od" value="' + esc(o[0]) + '" aria-label="Opening date"><input type="time" class="text-input" data-w="ot" value="' + esc(o[1]) + '" aria-label="Opening time (optional)"></div>' +
      '<div class="wr-line"><span class="wl">Closes</span><input type="date" class="text-input" data-w="cd" value="' + esc(c[0]) + '" aria-label="Closing date"><input type="time" class="text-input" data-w="ct" value="' + esc(c[1]) + '" aria-label="Closing time (optional)"></div>' +
      '<button type="button" class="icon-button" data-rmw aria-label="Remove window">&times;</button></div>';
  }
  function readWindows() {
    return Array.prototype.map.call(document.querySelectorAll("#ad-windows .window-row"), function (row) {
      function v(k) { return row.querySelector('[data-w="' + k + '"]').value; }
      var od = v("od"), ot = v("ot"), cd = v("cd"), ct = v("ct");
      return { opens: od ? od + (ot ? "T" + ot : "") : null, closes: cd ? cd + (ct ? "T" + ct : "") : null };
    }).filter(function (w) { return w.opens || w.closes; });
  }
  $("ad-add-window").addEventListener("click", function () { $("ad-windows").insertAdjacentHTML("beforeend", windowRow(null)); previewStatus(); });
  $("ad-windows").addEventListener("click", function (ev) { var b = ev.target.closest("[data-rmw]"); if (b) { b.closest(".window-row").remove(); previewStatus(); } });

  function previewStatus() {
    // A quick client-side read of the windows; the server's live status is authoritative.
    var now = new Date(), wins = readWindows(), text = "";
    for (var i = 0; i < wins.length; i++) {
      var o = wins[i].opens ? new Date(wins[i].opens.length === 10 ? wins[i].opens + "T00:00" : wins[i].opens) : null;
      var c = wins[i].closes ? new Date(wins[i].closes.length === 10 ? wins[i].closes + "T23:59:59" : wins[i].closes) : null;
      if ((!o || o <= now) && (!c || now <= c)) { text = "Open now" + (c ? " until " + c.toLocaleString("en-CA", { dateStyle: "medium" }) : ""); break; }
    }
    if (!text && wins.length) text = "Closed now (based on these windows)";
    $("ad-preview").textContent = text ? "Preview: " + text : "";
  }

  // ---------- drawer ----------
  var lastFocus;
  function fill(g) {
    form.reset();
    var f = form.elements;
    f.id.value = g.id || ""; f.id.readOnly = !state.creating;
    ["name", "body", "level", "instrument", "url", "how_you_get_it", "amount_text", "typical_source", "status"].forEach(function (k) { f[k].value = g[k] == null ? "" : g[k]; });
    f.typical_amount.value = g.typical_amount == null ? "" : g.typical_amount;
    f.effort_hours.value = g.effort_hours == null ? "" : g.effort_hours;
    f.approval_prior.value = g.approval_prior == null ? "" : g.approval_prior;
    f.active.checked = g.active !== false;
    f.check_first.value = (g.check_first || []).join("\n");
    f.rules.value = JSON.stringify(g.rules || {}, null, 2);
    f.deadlines.value = ((g.dates && g.dates.deadlines) || []).join(", ");
    $("ad-windows").innerHTML = ((g.dates && g.dates.windows) || []).map(windowRow).join("");
    form.querySelectorAll('input[name="allowed_buckets"]').forEach(function (b) { b.checked = (g.allowed_buckets || []).indexOf(b.value) !== -1; });
    $("ad-title").textContent = g.name || "New program";
    $("ad-kicker").textContent = state.creating ? "New program" : "Edit program";
    $("ad-updated").textContent = g.updated_at ? "Last updated " + fmtWhen(g.updated_at) + (g.updated_by ? " by " + g.updated_by : "") : "";
    $("ad-delete").hidden = state.creating;
    $("ad-errors").hidden = true;
    previewStatus();
  }
  function open(id) {
    state.creating = false;
    state.editing = state.grants.filter(function (g) { return g.id === id; })[0];
    if (!state.editing) return;
    fill(state.editing); show();
  }
  function show() {
    lastFocus = document.activeElement;
    $("ad-scrim").hidden = false; $("ad-drawer").hidden = false;
    requestAnimationFrame(function () { document.body.classList.add("drawer-open"); });
    var lock = !state.writable;
    form.querySelectorAll("input, select, textarea, #ad-save, #ad-delete, #ad-add-window").forEach(function (el) { el.disabled = lock; });
    if (lock) showFormErrors(["Seed Firestore before editing. Until then the platform runs on the bundled data."]);
    setTimeout(function () { (state.creating ? form.elements.id : form.elements.name).focus(); }, 60);
  }
  function close() {
    document.body.classList.remove("drawer-open");
    setTimeout(function () { $("ad-scrim").hidden = true; $("ad-drawer").hidden = true; }, 250);
    if (lastFocus) lastFocus.focus();
  }
  $("ad-close").addEventListener("click", close);
  $("ad-cancel").addEventListener("click", close);
  $("ad-scrim").addEventListener("click", close);
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape" && !$("ad-drawer").hidden) close(); });
  form.addEventListener("input", function (ev) { if (ev.target.closest("#ad-windows")) previewStatus(); });

  $("ad-new").addEventListener("click", function () {
    state.creating = true; state.editing = null;
    fill({ status: "unknown", active: true, rules: {}, check_first: [], effort_hours: 10, approval_prior: 0.4, typical_amount: 0 });
    show();
  });

  function showFormErrors(list) {
    $("ad-error-list").innerHTML = list.map(function (e) { return "<li>" + esc(e) + "</li>"; }).join("");
    $("ad-errors").hidden = false;
    $("ad-errors").scrollIntoView({ block: "nearest" });
  }

  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    var f = form.elements, rules;
    try { rules = JSON.parse(f.rules.value || "{}"); } catch (e) { showFormErrors(["Eligibility rules aren't valid JSON: " + e.message]); return; }
    var id = f.id.value.trim();
    var body = {
      create: state.creating,
      name: f.name.value, body: f.body.value, level: f.level.value, instrument: f.instrument.value, url: f.url.value.trim(),
      how_you_get_it: f.how_you_get_it.value, amount_text: f.amount_text.value, typical_source: f.typical_source.value,
      typical_amount: f.typical_amount.value === "" ? null : Number(f.typical_amount.value),
      effort_hours: f.effort_hours.value === "" ? null : Number(f.effort_hours.value),
      approval_prior: f.approval_prior.value === "" ? null : Number(f.approval_prior.value),
      status: f.status.value, active: f.active.checked,
      check_first: f.check_first.value.split("\n"), rules: rules,
      dates: { windows: readWindows(), deadlines: f.deadlines.value.split(",").map(function (s) { return s.trim(); }).filter(Boolean) },
      allowed_buckets: Array.prototype.map.call(form.querySelectorAll('input[name="allowed_buckets"]:checked'), function (b) { return b.value; }),
      prior_source: state.editing ? state.editing.prior_source : "placeholder"
    };
    var btn = $("ad-save"); btn.disabled = true; btn.textContent = "Saving…";
    api("PUT", "/api/admin/grants/" + encodeURIComponent(id || "_"), body).then(function (d) {
      if (d.errors) { showFormErrors(d.errors); return; }
      toast((state.creating ? "Created " : "Saved ") + d.grant.name);
      close();
      return load();
    }).catch(function (e) { if (e.message !== "signed out") showFormErrors(["Couldn't save. Check your connection."]); })
      .then(function () { btn.disabled = false; btn.textContent = "Save changes"; });
  });

  $("ad-delete").addEventListener("click", function () {
    var g = state.editing;
    if (!g || !window.confirm("Delete “" + g.name + "” permanently? To keep it but stop showing it, untick “Visible on the platform” instead.")) return;
    api("DELETE", "/api/admin/grants/" + encodeURIComponent(g.id)).then(function (d) {
      if (d.errors) { showFormErrors(d.errors); return; }
      toast("Deleted " + g.name); close(); return load();
    });
  });

  // ---------- seed ----------
  $("ad-seed").addEventListener("click", function () {
    var overwrite = $("ad-overwrite").checked;
    var msg = overwrite
      ? "Overwrite every program in Firestore with the bundled data? Edits made in this panel will be lost."
      : "Copy the bundled programs that aren't in Firestore yet? Existing programs are left as they are.";
    if (!window.confirm(msg)) return;
    var btn = $("ad-seed"); btn.disabled = true; btn.textContent = "Seeding…";
    api("POST", "/api/admin/seed", { overwrite: overwrite }).then(function (d) {
      if (d.errors) { toast(d.errors[0], true); return; }
      toast("Seeded: " + d.written + " of " + d.total + " programs written to Firestore.");
      $("ad-overwrite").checked = false;
      return load();
    }).catch(function (e) { if (e.message !== "signed out") toast("Seeding failed. Check the server log.", true); })
      .then(function () { btn.disabled = false; btn.textContent = "Seed Firestore"; });
  });

  load().catch(function () { $("ad-status").innerHTML = '<p class="admin-status-line"><span class="dot dot--bad"></span> Couldn\'t load programs.</p>'; });
})();
