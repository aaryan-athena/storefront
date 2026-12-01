/* Sign in / create account with Firebase Auth, then exchange the ID token for a server session cookie.
   Firebase keeps no session in the browser (in-memory persistence): the HttpOnly cookie set by
   /auth/session is the only thing that keeps the user signed in, so signing out is one server call. */
const CFG = window.SF_AUTH || {};
const $ = (id) => document.getElementById(id);
const alertBox = $("auth-alert");
let mode = "signin";

function showAlert(msg, kind = "error") {
  if (!alertBox) return;
  alertBox.textContent = msg;
  alertBox.className = "auth-alert" + (kind === "ok" ? " auth-alert--ok" : "");
  alertBox.hidden = false;
}
function clearAlert() { if (alertBox) alertBox.hidden = true; }

async function startSession(body) {
  const r = await fetch("/auth/session", {
    method: "POST", headers: { "Content-Type": "application/json" }, credentials: "same-origin",
    body: JSON.stringify({ ...body, next: CFG.next })
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || "Sign-in failed. Please try again.");
  location.assign(d.next || CFG.next || "/assess");
}

const MESSAGES = {
  "auth/invalid-credential": "That email and password don't match an account.",
  "auth/wrong-password": "That email and password don't match an account.",
  "auth/user-not-found": "That email and password don't match an account.",
  "auth/invalid-email": "Enter a valid email address.",
  "auth/missing-password": "Enter your password.",
  "auth/email-already-in-use": "An account with this email already exists. Sign in instead.",
  "auth/weak-password": "Choose a password of at least 6 characters.",
  "auth/too-many-requests": "Too many attempts. Wait a few minutes, or reset your password.",
  "auth/popup-closed-by-user": "The Google window was closed before signing in.",
  "auth/cancelled-popup-request": "The Google window was closed before signing in.",
  "auth/popup-blocked": "The browser blocked the Google window. Allow pop-ups for this site and try again.",
  "auth/operation-not-allowed": "This sign-in method isn't enabled for the project yet.",
  "auth/unauthorized-domain": "This domain isn't authorised for sign-in. Add it in Firebase Authentication settings.",
  "auth/network-request-failed": "Couldn't reach the sign-in service. Check your connection."
};
const friendly = (e) => MESSAGES[e && e.code] || (e && e.message) || "Something went wrong. Please try again.";

function setMode(next, keepAlert) {
  mode = next;
  document.querySelectorAll("[data-mode]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.mode === mode)));
  document.querySelector(".auth-tabs")?.classList.toggle("is-signup", mode === "signup");
  document.querySelectorAll("[data-only]").forEach((el) => { el.hidden = el.dataset.only !== mode; });
  const pw = $("auth-password");
  if (pw) pw.autocomplete = mode === "signup" ? "new-password" : "current-password";
  const submit = $("auth-submit");
  if (submit) submit.textContent = mode === "signup" ? "Create account" : "Sign in";
  if (!keepAlert) clearAlert();
}
document.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));

function busy(btn, on, label) {
  if (!btn) return;
  btn.disabled = on;
  if (on) { btn.dataset.label = btn.textContent; btn.textContent = label; } else if (btn.dataset.label) btn.textContent = btn.dataset.label;
}

$("auth-reveal")?.addEventListener("click", (e) => {
  const pw = $("auth-password"), show = pw.type === "password";
  pw.type = show ? "text" : "password";
  e.currentTarget.textContent = show ? "Hide" : "Show";
  e.currentTarget.setAttribute("aria-pressed", String(show));
  e.currentTarget.setAttribute("aria-label", show ? "Hide password" : "Show password");
});

// ---------- Firebase ----------
if (CFG.firebaseConfig) {
  const V = "10.12.2";
  const [{ initializeApp }, A] = await Promise.all([
    import(`https://www.gstatic.com/firebasejs/${V}/firebase-app.js`),
    import(`https://www.gstatic.com/firebasejs/${V}/firebase-auth.js`)
  ]);
  const auth = A.getAuth(initializeApp(CFG.firebaseConfig));
  await A.setPersistence(auth, A.inMemoryPersistence);
  if (CFG.signedOut) { await A.signOut(auth).catch(() => {}); showAlert("You've been signed out.", "ok"); }

  $("auth-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    clearAlert();
    const email = $("auth-email").value.trim(), password = $("auth-password").value;
    if (!email || !password) { showAlert("Enter your email and password."); return; }
    const btn = $("auth-submit");
    busy(btn, true, mode === "signup" ? "Creating account…" : "Signing in…");
    try {
      let cred;
      if (mode === "signup") {
        cred = await A.createUserWithEmailAndPassword(auth, email, password);
        const name = $("auth-name").value.trim();
        if (name) await A.updateProfile(cred.user, { displayName: name });
        A.sendEmailVerification(cred.user).catch(() => {});
      } else {
        cred = await A.signInWithEmailAndPassword(auth, email, password);
      }
      await startSession({ idToken: await cred.user.getIdToken(true) });
    } catch (e) {
      showAlert(friendly(e));
      busy(btn, false);
    }
  });

  $("auth-forgot")?.addEventListener("click", async () => {
    const email = $("auth-email").value.trim();
    if (!email) { showAlert("Enter your email above, then choose “Forgot password?” again."); $("auth-email").focus(); return; }
    try {
      await A.sendPasswordResetEmail(auth, email);
      showAlert("If an account exists for " + email + ", a reset link is on its way.", "ok");
    } catch (e) { showAlert(friendly(e)); }
  });

  $("auth-google")?.addEventListener("click", async (ev) => {
    clearAlert();
    const btn = ev.currentTarget;
    busy(btn, true, "Opening Google…");
    try {
      const cred = await A.signInWithPopup(auth, new A.GoogleAuthProvider());
      await startSession({ idToken: await cred.user.getIdToken(true) });
    } catch (e) {
      showAlert(friendly(e));
      busy(btn, false);
    }
  });
} else if (CFG.signedOut) {
  showAlert("You've been signed out.", "ok");
}

// ---------- local development sign-in ----------
$("dev-form")?.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  clearAlert();
  try {
    await startSession({ devEmail: $("dev-email").value.trim(), devName: $("dev-name").value.trim() });
  } catch (e) { showAlert(e.message); }
});

// ?mode=signup / ?mode=reset (the old /signup and /reset pages) and ?deleted=1 after closing an account.
const params = new URLSearchParams(location.search);
setMode(params.get("mode") === "signup" ? "signup" : "signin", true);
if (params.get("deleted")) showAlert("Your account and everything held for it have been deleted.", "ok");
if (params.get("mode") === "reset") {
  showAlert("Enter your email, then choose “Forgot password?” to get a reset link.", "ok");
  $("auth-email")?.focus();
}
