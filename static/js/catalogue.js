/* Program catalogue: client-side search and filters. */
(function () {
  "use strict";
  var cards = Array.prototype.slice.call(document.querySelectorAll(".cat-card"));
  var q = document.getElementById("cat-q");
  var openOnly = document.getElementById("cat-open");
  var countEl = document.getElementById("cat-count");
  var empty = document.getElementById("cat-empty");
  var OPEN = { open: 1, rolling: 1, filing: 1 };
  var state = { level: "", kind: "" };
  var timer;

  function apply() {
    var terms = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    var shown = 0;
    cards.forEach(function (c) {
      var ok = (!state.level || c.dataset.level === state.level) &&
               (!state.kind || c.dataset.kind === state.kind) &&
               (!openOnly.checked || OPEN[c.dataset.status]) &&
               terms.every(function (t) { return c.dataset.text.indexOf(t) !== -1; });
      if (ok) {
        if (c.hidden) { c.hidden = false; c.classList.remove("pop-in"); void c.offsetWidth; c.classList.add("pop-in"); }
        shown++;
      } else {
        c.hidden = true;
      }
    });
    countEl.textContent = shown;
    empty.hidden = shown !== 0;
  }

  document.querySelectorAll(".chip[data-filter]").forEach(function (chip) {
    chip.setAttribute("aria-pressed", chip.classList.contains("is-on"));
    chip.addEventListener("click", function () {
      var f = chip.dataset.filter;
      state[f] = chip.dataset.value;
      document.querySelectorAll('.chip[data-filter="' + f + '"]').forEach(function (c) {
        var on = c === chip; c.classList.toggle("is-on", on); c.setAttribute("aria-pressed", on);
      });
      apply();
    });
  });
  q.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(apply, 120); });
  openOnly.addEventListener("change", apply);
  document.getElementById("cat-reset").addEventListener("click", function () {
    q.value = ""; openOnly.checked = false; state.level = ""; state.kind = "";
    document.querySelectorAll(".chip[data-filter]").forEach(function (c) {
      var on = c.dataset.value === ""; c.classList.toggle("is-on", on); c.setAttribute("aria-pressed", on);
    });
    apply();
  });
})();
