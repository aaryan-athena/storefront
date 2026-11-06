/* Site-wide behaviour: navigation, scroll-reveal, count-up numbers. */
(function () {
  "use strict";
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---- nav: mobile toggle + scrolled state ----
  var nav = document.getElementById("site-nav");
  var toggle = nav && nav.querySelector(".nav-toggle");
  if (toggle) {
    toggle.addEventListener("click", function () {
      var open = nav.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", open);
      toggle.setAttribute("aria-label", open ? "Close menu" : "Open menu");
    });
    nav.querySelectorAll(".nav-links a").forEach(function (a) {
      a.addEventListener("click", function () { nav.classList.remove("is-open"); toggle.setAttribute("aria-expanded", "false"); });
    });
  }
  function onScroll() { if (nav) nav.classList.toggle("is-scrolled", window.scrollY > 8); }
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  // ---- count-up ----
  function animateCount(el) {
    var target = Number(el.getAttribute("data-count"));
    if (!isFinite(target) || el.dataset.counted) return;
    el.dataset.counted = "1";
    if (reduceMotion || target === 0) { el.textContent = target; return; }
    var dur = Math.min(1400, 500 + target * 12), t0 = null;
    function frame(t) {
      if (t0 === null) t0 = t;
      var k = Math.min(1, (t - t0) / dur);
      el.textContent = Math.round(target * (1 - Math.pow(1 - k, 3)));
      if (k < 1) requestAnimationFrame(frame);
    }
    el.textContent = "0";
    requestAnimationFrame(frame);
  }
  function countUp(root) {
    (root || document).querySelectorAll("[data-count]").forEach(function (el) { delete el.dataset.counted; animateCount(el); });
  }
  window.SF = { countUp: countUp };

  // ---- scroll reveal ----
  var revealables = document.querySelectorAll("[data-reveal]");
  if (!("IntersectionObserver" in window) || reduceMotion) {
    revealables.forEach(function (el) { el.classList.add("is-in"); });
    document.querySelectorAll("[data-count]").forEach(function (el) { el.dataset.counted = "1"; });
    return;
  }
  var io = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (!e.isIntersecting) return;
      e.target.classList.add("is-in");
      e.target.querySelectorAll("[data-count]").forEach(animateCount);
      if (e.target.hasAttribute("data-count")) animateCount(e.target);
      io.unobserve(e.target);
    });
  }, { threshold: 0.15, rootMargin: "0px 0px -40px 0px" });
  revealables.forEach(function (el) { io.observe(el); });

  // Counters outside reveal blocks (e.g. hero preview) animate once visible.
  document.querySelectorAll("[data-count]").forEach(function (el) {
    if (!el.closest("[data-reveal]") && !el.closest("[data-view]")) io.observe(el);
  });
})();
