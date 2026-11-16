/* Account pages: sign in, create account, password reset, email-link actions, dashboard, settings.
   Firebase does the work; this file is the forms, messages and page states around it. */
import { auth, api } from "./auth.js";
import {
  signInWithEmailAndPassword, createUserWithEmailAndPassword, updateProfile, sendPasswordResetEmail,
  verifyPasswordResetCode, confirmPasswordReset, applyActionCode, reauthenticateWithCredential,
  EmailAuthProvider, updatePassword, deleteUser,
} from "https://www.gstatic.com/firebasejs/10.14.1/firebase-auth.js";

const PAGE = document.body.dataset.page;
const MIN_PASSWORD = 12;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const $ = (id) => document.getElementById(id);

// ---------- messages ----------
const MESSAGES = {
  "auth/invalid-credential": "Those details do not match an account.",
  "auth/invalid-login-credentials": "Those details do not match an account.",
  "auth/wrong-password": "That password is not right.",
  "auth/user-not-found": "Those details do not match an account.",
  "auth/invalid-email": "Enter an email address in the right form, like name@example.com.",
  "auth/email-already-in-use": "There is already an account for that address. Sign in instead, or reset its password.",
  "auth/weak-password": `Choose a longer password: at least ${MIN_PASSWORD} characters.`,
  "auth/password-does-not-meet-requirements": "That password does not meet this site's password rules. Try a longer one.",
  "auth/too-many-requests": "Too many attempts in a short time. Wait a few minutes, then try again.",
  "auth/network-request-failed": "Storefront could not be reached. Check the connection and try again.",
  "auth/user-disabled": "This account has been switched off. Get in touch to have it looked at.",
  "auth/requires-recent-login": "For safety, sign out and sign back in before doing this.",
  "auth/expired-action-code": "This link has expired.",
  "auth/invalid-action-code": "This link has already been used or was never valid.",
  "auth/operation-not-allowed": "Email and password sign-in is not switched on for this site yet.",
};
function message(err) {
  return MESSAGES[err && err.code] || "Something went wrong. Try again in a moment.";
}

// ---------- form helpers ----------
function showErrors(box, list) {
  document.querySelectorAll(".has-error").forEach((el) => {
    if (box.closest("form, [data-panel], .auth-card, .settings-block").contains(el)) el.classList.remove("has-error");
  });
  if (!list.length) { box.hidden = true; return; }
  box.querySelector(".error-summary-list").innerHTML = list.map((e) => {
    if (e.field) { const q = $("q-" + e.field); if (q) q.classList.add("has-error"); }
    const text = escapeHtml(e.message);
    return "<li>" + (e.field ? `<a href="#${e.field}" data-focus="${e.field}">${text}</a>` : text) + "</li>";
  }).join("");
  box.hidden = false;
  box.classList.remove("shake"); void box.offsetWidth; box.classList.add("shake");
  box.focus();
}
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function busy(form, on, label) {
  const btn = form.querySelector('button[type="submit"]');
  if (!btn.dataset.label) btn.dataset.label = btn.textContent;
  btn.disabled = on;
  btn.textContent = on ? label : btn.dataset.label;
  form.classList.toggle("is-busy", on);
}
function showPanel(name) {
  document.querySelectorAll("[data-panel]").forEach((p) => { p.hidden = p.dataset.panel !== name; });
  const panel = document.querySelector(`[data-panel="${name}"]`);
  const h = panel && panel.querySelector("h1");
  if (h) h.focus({ preventScroll: true });
}
function nextUrl(fallback = "/dashboard") {
  const n = new URLSearchParams(location.search).get("next") || "";
  return n.startsWith("/") && !n.startsWith("//") ? n : fallback;
}
function fmtDate(value, withTime) {
  if (!value) return "Not recorded";
  const d = value.toDate ? value.toDate() : new Date(value);
  if (isNaN(d)) return "Not recorded";
  const date = d.toLocaleDateString("en-CA", { day: "numeric", month: "long", year: "numeric" });
  if (!withTime) return date;
  return date + " at " + d.toLocaleTimeString("en-CA", { hour: "numeric", minute: "2-digit" });
}

document.addEventListener("click", (ev) => {
  const t = ev.target.closest("[data-toggle-password]");
  if (t) {
    const input = $(t.dataset.togglePassword);
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    t.setAttribute("aria-pressed", show);
    t.firstChild.textContent = show ? "Hide" : "Show";
    return;
  }
  const f = ev.target.closest("[data-focus]");
  if (f) { ev.preventDefault(); const el = $(f.dataset.focus); if (el) { el.focus(); el.scrollIntoView({ block: "center" }); } return; }
  const p = ev.target.closest("[data-show-panel]");
  if (p) showPanel(p.dataset.showPanel);
});

// Carry ?next= across the sign-in / create-account links.
document.querySelectorAll("[data-keep-next]").forEach((a) => {
  const n = new URLSearchParams(location.search).get("next");
  if (n) a.href += "?next=" + encodeURIComponent(n);
});

// ---------- password strength + match ----------
function strength(pw) {
  if (!pw) return { score: 0, text: "" };
  if (pw.length < MIN_PASSWORD) return { score: 1, text: `${MIN_PASSWORD - pw.length} more character${MIN_PASSWORD - pw.length === 1 ? "" : "s"} to go.` };
  const words = pw.trim().split(/[\s\-_.]+/).filter(Boolean).length;
  const kinds = [/[a-z]/, /[A-Z]/, /\d/, /[^\w\s]/].filter((r) => r.test(pw)).length;
  if (pw.length >= 20 || (words >= 3 && pw.length >= 16)) return { score: 4, text: "Strong. That will take some guessing." };
  if (pw.length >= 16 || kinds >= 3) return { score: 3, text: "Good. Long enough to be hard to guess." };
  return { score: 2, text: "Long enough. A few more letters would make it stronger." };
}
function wirePasswordPair(pwId, againId) {
  const pw = $(pwId), again = $(againId), match = $("pw-match");
  const meter = $(pwId + "-meter"), meterText = $(pwId + "-meter-text");
  function update() {
    if (meter) {
      const s = strength(pw.value);
      meter.dataset.score = s.score;
      meterText.textContent = s.text;
    }
    if (match) {
      if (!again.value) { match.hidden = true; return; }
      const ok = again.value === pw.value;
      match.hidden = false;
      match.className = "pw-match " + (ok ? "is-ok" : "is-bad");
      match.textContent = ok ? "Passwords match" : "The two passwords are not the same yet";
    }
  }
  pw.addEventListener("input", update);
  again.addEventListener("input", update);
}
function checkNewPassword(pw, again, errs, pwField = "password", againField = "password2") {
  if (pw.length < MIN_PASSWORD) errs.push({ field: pwField, message: `Choose a password of at least ${MIN_PASSWORD} characters.` });
  else if (pw !== again) errs.push({ field: againField, message: "The two passwords are not the same." });
}

// ---------- pages ----------
const pages = {
  async signin() {
    const user = await authReady();
    if (user) { location.replace(nextUrl()); return; }
    const form = $("signin-form"), box = $("form-errors");
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const email = $("email").value.trim(), pw = $("password").value;
      const errs = [];
      if (!EMAIL_RE.test(email)) errs.push({ field: "email", message: "Enter the email address on the account." });
      if (!pw) errs.push({ field: "password", message: "Enter the password." });
      showErrors(box, errs);
      if (errs.length) return;
      busy(form, true, "Signing in");
      try {
        await signInWithEmailAndPassword(auth, email, pw);
        location.replace(nextUrl());
      } catch (e) {
        busy(form, false);
        $("password").value = "";
        showErrors(box, [{ message: message(e) }]);
      }
    });
  },

  async signup() {
    const user = await authReady();
    if (user) { location.replace(nextUrl()); return; }
    const form = $("signup-form"), box = $("form-errors");
    wirePasswordPair("password", "password2");
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const name = $("business_name").value.trim(), email = $("email").value.trim();
      const pw = $("password").value, again = $("password2").value;
      const errs = [];
      if (name.length > 120) errs.push({ field: "business_name", message: "Keep the business name under 120 characters." });
      if (!EMAIL_RE.test(email)) errs.push({ field: "email", message: "Enter an email address in the right form, like name@example.com." });
      checkNewPassword(pw, again, errs);
      showErrors(box, errs);
      if (errs.length) return;
      busy(form, true, "Creating the account");
      try {
        const cred = await createUserWithEmailAndPassword(auth, email, pw);
        if (name) await updateProfile(cred.user, { displayName: name });
        location.replace(nextUrl());
      } catch (e) {
        busy(form, false);
        const field = e.code === "auth/email-already-in-use" || e.code === "auth/invalid-email" ? "email"
          : e.code && e.code.includes("password") ? "password" : null;
        showErrors(box, [{ field, message: message(e) }]);
      }
    });
  },

  async reset() {
    const form = $("reset-form"), box = $("form-errors");
    const prefill = new URLSearchParams(location.search).get("email");
    if (prefill) $("email").value = prefill;
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const email = $("email").value.trim();
      if (!EMAIL_RE.test(email)) { showErrors(box, [{ field: "email", message: "Enter the email address on the account." }]); return; }
      showErrors(box, []);
      busy(form, true, "Sending");
      try {
        await sendPasswordResetEmail(auth, email, { url: location.origin + "/signin" });
      } catch (e) {
        // An unknown address gets the same answer as a known one, so nobody can test which exist.
        if (e.code !== "auth/user-not-found") {
          busy(form, false);
          showErrors(box, [{ field: e.code === "auth/invalid-email" ? "email" : null, message: message(e) }]);
          return;
        }
      }
      busy(form, false);
      $("sent-to").textContent = email;
      showPanel("sent");
    });
  },

  async action() {
    const q = new URLSearchParams(location.search);
    const mode = q.get("mode"), code = q.get("oobCode");
    if (!code) { showPanel("invalid"); return; }
    if (mode === "verifyEmail") {
      try { await applyActionCode(auth, code); showPanel("verified"); } catch (e) { showPanel("invalid"); }
      return;
    }
    if (mode !== "resetPassword") { showPanel("invalid"); return; }
    let email;
    try { email = await verifyPasswordResetCode(auth, code); } catch (e) { showPanel("invalid"); return; }
    $("reset-email").textContent = email;
    showPanel("choose");
    wirePasswordPair("password", "password2");
    const form = $("newpw-form"), box = $("form-errors");
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const pw = $("password").value, again = $("password2").value, errs = [];
      checkNewPassword(pw, again, errs);
      showErrors(box, errs);
      if (errs.length) return;
      busy(form, true, "Setting the password");
      try {
        await confirmPasswordReset(auth, code, pw);
        showPanel("done");
      } catch (e) {
        busy(form, false);
        if (e.code === "auth/expired-action-code" || e.code === "auth/invalid-action-code") showPanel("invalid");
        else showErrors(box, [{ field: e.code && e.code.includes("password") ? "password" : null, message: message(e) }]);
      }
    });
  },

  async dashboard() {
    const user = await requireUser();
    if (!user) return;
    if (user.displayName) { $("dash-title").textContent = user.displayName; document.title = user.displayName + " · Storefront"; }
    $("d-name").textContent = user.displayName || "Not given";
    fillMeta(user);
    const profile = await api.profile();
    const services = profile.services || {};
    ["register", "allocator"].forEach((key) => {
      const s = services[key] || {};
      const status = document.querySelector(`[data-service-status="${key}"]`);
      const meta = document.querySelector(`[data-service-meta="${key}"]`);
      if (s.answers) { status.textContent = "Answers saved"; status.className = "status-tag tag-open"; }
      else if (s.lastOpened) { status.textContent = "Opened"; status.className = "status-tag tag-rolling"; }
      meta.textContent = s.lastOpened ? "Last opened " + fmtDate(s.lastOpened, true) : "";
    });
    reveal();
  },

  async account() {
    const user = await requireUser();
    if (!user) return;
    fillMeta(user);
    $("business_name").value = user.displayName || "";
    reveal();

    // Business name
    const nameForm = $("name-form");
    nameForm.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const name = $("business_name").value.trim(), box = $("name-errors");
      $("name-ok").hidden = true;
      if (name.length > 120) { showErrors(box, [{ field: "business_name", message: "Keep the business name under 120 characters." }]); return; }
      showErrors(box, []);
      busy(nameForm, true, "Saving");
      try {
        await updateProfile(auth.currentUser, { displayName: name || null });
        ok("name-ok", name ? "Saved." : "Removed.");
      } catch (e) { showErrors(box, [{ message: message(e) }]); }
      busy(nameForm, false);
    });

    // Password
    const pwForm = $("pw-form");
    wirePasswordPair("password", "password2");
    pwForm.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const box = $("pw-errors"), current = $("current_password").value;
      const pw = $("password").value, again = $("password2").value, errs = [];
      $("pw-ok").hidden = true;
      if (!current) errs.push({ field: "current_password", message: "Enter the current password." });
      checkNewPassword(pw, again, errs);
      showErrors(box, errs);
      if (errs.length) return;
      busy(pwForm, true, "Changing the password");
      try {
        await reauthenticateWithCredential(auth.currentUser, EmailAuthProvider.credential(auth.currentUser.email, current));
        await updatePassword(auth.currentUser, pw);
        pwForm.reset();
        $("pw-match").hidden = true;
        $("password-meter").dataset.score = 0; $("password-meter-text").textContent = "";
        ok("pw-ok", "The password is changed. Other devices have been signed out.");
      } catch (e) {
        const wrong = ["auth/wrong-password", "auth/invalid-credential", "auth/invalid-login-credentials"].includes(e.code);
        showErrors(box, [{ field: wrong ? "current_password" : null, message: wrong ? "The current password is not right." : message(e) }]);
      }
      busy(pwForm, false);
    });

    // Delete
    const delForm = $("delete-form");
    delForm.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const box = $("delete-errors"), pw = $("delete_password").value, errs = [];
      if (!pw) errs.push({ field: "delete_password", message: "Enter your password to delete the account." });
      if (!$("delete_confirm").checked) errs.push({ field: "delete_confirm", message: "Tick the box to confirm that you understand this cannot be undone." });
      showErrors(box, errs);
      if (errs.length) return;
      busy(delForm, true, "Deleting the account");
      try {
        const u = auth.currentUser;
        await reauthenticateWithCredential(u, EmailAuthProvider.credential(u.email, pw));
        const token = await u.getIdToken();
        const r = await fetch("/api/me/record", { method: "DELETE", headers: { Authorization: "Bearer " + token } });
        if (!r.ok && r.status !== 204) throw { code: "storefront/record" };
        await api.deleteData();
        window.__sfLeaving = true;
        await deleteUser(u);
        try { sessionStorage.clear(); localStorage.removeItem("sf.signedIn"); } catch (e) { /* ignore */ }
        location.replace("/?account=deleted");
      } catch (e) {
        window.__sfLeaving = false;
        busy(delForm, false);
        const wrong = ["auth/wrong-password", "auth/invalid-credential", "auth/invalid-login-credentials"].includes(e.code);
        showErrors(box, [{ field: wrong ? "delete_password" : null,
          message: wrong ? "That password is not right, so nothing has been deleted." : "The account could not be deleted. Nothing has been removed; try again in a moment." }]);
      }
    });
  },
};

function ok(id, text) { const el = $(id); el.textContent = text; el.hidden = false; }
function fillMeta(user) {
  $("d-created").textContent = fmtDate(user.metadata.creationTime);
  $("d-signed").textContent = fmtDate(user.metadata.lastSignInTime, true);
}
function reveal() {
  document.querySelectorAll('[data-gate="loading"]').forEach((el) => { el.hidden = true; });
  document.querySelectorAll('[data-gate="content"]').forEach((el) => {
    el.hidden = false;
    el.querySelectorAll("[data-reveal]").forEach((r) => r.classList.add("is-in"));
  });
}
async function authReady() { return (await window.SFAuth.ready) ? api.user : null; }
async function requireUser() {
  const ready = await window.SFAuth.ready;
  if (!ready) {
    document.querySelectorAll('[data-gate="loading"]').forEach((el) => { el.textContent = "The sign-in service could not be reached. Check the connection and reload the page."; });
    return null;
  }
  if (!api.user) { location.replace("/signin?next=" + encodeURIComponent(location.pathname)); return null; }
  return api.user;
}

// Leave the page if the account signs out in another tab.
document.addEventListener("sf:auth", (ev) => {
  if (!ev.detail.user && !window.__sfLeaving && (PAGE === "dashboard" || PAGE === "account")) location.replace("/signin");
});

if (pages[PAGE]) pages[PAGE]();
