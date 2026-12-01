/* Account settings: business name, password change, learning record, account deletion.
   Ported from origin/main onto server sessions. Sensitive actions re-authenticate with Firebase in
   the browser (in-memory only); the server checks the fresh token before deleting anything. */
const CFG = window.SF_ACCOUNT || {};
const $ = (id) => document.getElementById(id);

// ---------- helpers ----------
function showErrors(boxId, list) {
  const box = $(boxId);
  if (!box) return;
  box.querySelector("ul").innerHTML = list.map((m) => `<li>${escapeHtml(m)}</li>`).join("");
  box.hidden = !list.length;
  if (list.length) box.focus({ preventScroll: false });
}
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function ok(id, text) { const el = $(id); if (!el) return; el.textContent = text; el.hidden = false; setTimeout(() => { el.hidden = true; }, 6000); }
function busy(form, on) {
  const btn = form.querySelector('button[type="submit"]');
  if (!btn) return;
  btn.disabled = on;
  form.classList.toggle("is-busy", on);
}
async function send(method, url, body) {
  const r = await fetch(url, {
    method, credentials: "same-origin",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined
  });
  if (r.status === 401 && url !== "/api/me/delete") { location.href = "/login?next=/account"; throw new Error("signed out"); }
  const data = r.status === 204 ? {} : await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || (data.errors && data.errors[0] && data.errors[0].message) || "Something went wrong. Please try again.");
  return data;
}
const MESSAGES = {
  "auth/invalid-credential": "That password isn't right.",
  "auth/wrong-password": "That password isn't right.",
  "auth/too-many-requests": "Too many attempts. Wait a few minutes and try again.",
  "auth/weak-password": "Choose a stronger password.",
  "auth/requires-recent-login": "Please enter your current password again.",
  "auth/popup-closed-by-user": "The Google window was closed before confirming.",
  "auth/user-mismatch": "Confirm with the same Google account you signed in with.",
  "auth/network-request-failed": "Couldn't reach the sign-in service. Check your connection."
};
const friendly = (e) => MESSAGES[e && e.code] || (e && e.message) || "Something went wrong. Please try again.";

// ---------- password show/hide, strength, match ----------
document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const input = $(btn.dataset.togglePassword), show = input.type === "password";
    input.type = show ? "text" : "password";
    btn.firstChild.textContent = show ? "Hide" : "Show";
    btn.setAttribute("aria-pressed", String(show));
  });
});
function strength(pw) {
  if (!pw) return 0;
  let score = pw.length >= 12 ? 2 : pw.length >= 8 ? 1 : 0;
  if (/[a-z]/.test(pw) && /[A-Z]/.test(pw)) score++;
  if (/\d/.test(pw) && /[^A-Za-z0-9]/.test(pw)) score++;
  return Math.max(1, Math.min(4, score));
}
const LABELS = ["", "Weak", "Fair", "Good", "Strong"];
if ($("password")) {
  const update = () => {
    const pw = $("password").value, again = $("password2").value, s = strength(pw);
    $("password-meter").dataset.score = pw ? s : 0;
    $("password-meter-text").textContent = pw ? `Strength: ${LABELS[s]}` : "";
    const m = $("pw-match");
    if (!again) { m.hidden = true; return; }
    m.hidden = false;
    m.className = "pw-match " + (pw === again ? "is-ok" : "is-bad");
    m.textContent = pw === again ? "The passwords match" : "The passwords don't match yet";
  };
  $("password").addEventListener("input", update);
  $("password2").addEventListener("input", update);
}

// ---------- Firebase (loaded only when an action needs it) ----------
let fb = null;
async function firebase() {
  if (fb) return fb;
  if (!CFG.firebaseConfig) throw new Error("Sign-in isn't configured on this server.");
  const V = "10.12.2";
  const [{ initializeApp }, A] = await Promise.all([
    import(`https://www.gstatic.com/firebasejs/${V}/firebase-app.js`),
    import(`https://www.gstatic.com/firebasejs/${V}/firebase-auth.js`)
  ]);
  const auth = A.getAuth(initializeApp(CFG.firebaseConfig));
  await A.setPersistence(auth, A.inMemoryPersistence);
  fb = { auth, A };
  return fb;
}
/** Sign in again right now and return the user (fresh token for sensitive actions). */
async function reauthenticate(password) {
  const { auth, A } = await firebase();
  if (CFG.provider === "google.com") {
    const provider = new A.GoogleAuthProvider();
    provider.setCustomParameters({ login_hint: CFG.email });
    const cred = await A.signInWithPopup(auth, provider);
    if ((cred.user.email || "").toLowerCase() !== (CFG.email || "").toLowerCase()) {
      await A.signOut(auth);
      throw Object.assign(new Error(), { code: "auth/user-mismatch" });
    }
    return cred.user;
  }
  return (await A.signInWithEmailAndPassword(auth, CFG.email, password)).user;
}

// ---------- business name ----------
$("name-form")?.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const form = ev.currentTarget;
  showErrors("name-errors", []);
  busy(form, true);
  try {
    const d = await send("PUT", "/api/me/profile", { business_name: $("business_name").value });
    ok("name-ok", d.business_name ? "Saved." : "Removed.");
  } catch (e) { if (e.message !== "signed out") showErrors("name-errors", [e.message]); }
  busy(form, false);
});

// ---------- password ----------
$("pw-form")?.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const form = ev.currentTarget;
  const current = $("current_password").value, pw = $("password").value, again = $("password2").value;
  const errs = [];
  if (!current) errs.push("Enter your current password.");
  if (pw.length < 12) errs.push("Choose a new password of at least 12 characters.");
  else if (pw !== again) errs.push("The new passwords don't match.");
  else if (pw === current) errs.push("The new password must be different from the current one.");
  showErrors("pw-errors", errs);
  if (errs.length) return;
  busy(form, true);
  try {
    const { A } = await firebase();
    const user = await reauthenticate(current);
    await A.updatePassword(user, pw);
    // Re-mint this device's session from the new credentials; other devices are signed out by Firebase.
    await send("POST", "/auth/session", { idToken: await user.getIdToken(true), next: "/account" });
    form.reset();
    $("pw-match").hidden = true;
    $("password-meter").dataset.score = 0;
    $("password-meter-text").textContent = "";
    ok("pw-ok", "Password changed.");
  } catch (e) { if (e.message !== "signed out") showErrors("pw-errors", [friendly(e)]); }
  busy(form, false);
});

// ---------- learning record ----------
$("record-delete")?.addEventListener("click", async (ev) => {
  ev.currentTarget.disabled = true;
  try {
    await send("DELETE", "/api/me/record");
    ok("record-ok", "Removed.");
    if ($("record-state")) $("record-state").textContent = "None";
  } catch (e) { ev.currentTarget.disabled = false; }
});

// ---------- delete the account ----------
$("delete-form")?.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const form = ev.currentTarget;
  const errs = [];
  const pwInput = $("delete_password");
  if (pwInput && !pwInput.value) errs.push("Enter your password to confirm.");
  if (!$("delete_confirm").checked) errs.push("Tick the box to confirm you understand this cannot be undone.");
  showErrors("delete-errors", errs);
  if (errs.length) return;
  busy(form, true);
  try {
    let idToken = null;
    if (CFG.provider !== "dev") {
      const user = await reauthenticate(pwInput ? pwInput.value : null);
      idToken = await user.getIdToken(true);
    }
    await send("POST", "/api/me/delete", { idToken });
    try { sessionStorage.clear(); } catch (e) { /* ignore */ }
    location.assign("/login?deleted=1");
  } catch (e) {
    showErrors("delete-errors", [friendly(e)]);
    busy(form, false);
  }
});
