/* Firebase Authentication + per-account storage, shared by every page.
   Resolves window.SFAuth.ready with the API below once Firebase knows who is signed in
   (base.html resolves it with null when sign-in is not configured).

   Per-account data lives in Firestore at users/{uid}:
     { services: { register: { lastOpened, answers, savedAt },
                   allocator: { lastOpened, answers, savedAt } } }
   The business name is the Firebase Auth displayName. See firestore.rules. */
import { initializeApp } from "https://www.gstatic.com/firebasejs/10.14.1/firebase-app.js";
import {
  getAuth, onAuthStateChanged, signOut as fbSignOut,
} from "https://www.gstatic.com/firebasejs/10.14.1/firebase-auth.js";
import {
  getFirestore, doc, getDoc, setDoc, deleteDoc, serverTimestamp,
} from "https://www.gstatic.com/firebasejs/10.14.1/firebase-firestore.js";

const cfg = window.SF_FIREBASE;
export const app = initializeApp(cfg);
export const auth = getAuth(app);
export const db = getFirestore(app);

function userDoc(user) { return doc(db, "users", user.uid); }
function clean(value) { return JSON.parse(JSON.stringify(value == null ? null : value)); }

export const api = {
  enabled: true,
  user: null,

  async token() { return api.user ? api.user.getIdToken() : null; },

  /** The users/{uid} document, or {} when there is none or Firestore is unavailable. */
  async profile() {
    if (!api.user) return {};
    try {
      const snap = await getDoc(userDoc(api.user));
      return snap.exists() ? snap.data() : {};
    } catch (e) {
      console.warn("Storefront: could not read the account record", e);
      return {};
    }
  },

  async loadAnswers(service) {
    const p = await api.profile();
    return (p.services && p.services[service] && p.services[service].answers) || null;
  },

  async saveAnswers(service, answers) {
    if (!api.user) return;
    try {
      await setDoc(userDoc(api.user), {
        services: { [service]: { answers: clean(answers), savedAt: serverTimestamp() } },
      }, { merge: true });
    } catch (e) { console.warn("Storefront: could not save answers", e); }
  },

  /** Records that a service was opened, for "Last opened" on the dashboard. */
  async touch(service) {
    if (!api.user) return;
    try {
      await setDoc(userDoc(api.user), { services: { [service]: { lastOpened: serverTimestamp() } } }, { merge: true });
    } catch (e) { console.warn("Storefront: could not record the visit", e); }
  },

  async deleteData() {
    if (api.user) await deleteDoc(userDoc(api.user));
  },

  async signOut() {
    window.__sfLeaving = true;
    await fbSignOut(auth);
    location.href = "/";
  },
};

// ---- nav and page state ----
function reflect(user) {
  document.documentElement.classList.toggle("signed-in", !!user);
  try { localStorage.setItem("sf.signedIn", user ? "1" : "0"); } catch (e) { /* private mode */ }
  document.querySelectorAll("[data-user-email]").forEach((el) => { el.textContent = user ? user.email : ""; });
}

document.addEventListener("click", (ev) => {
  const btn = ev.target.closest("[data-signout]");
  if (btn) { ev.preventDefault(); api.signOut(); }
});

let first = true;
onAuthStateChanged(auth, (user) => {
  api.user = user;
  reflect(user);
  if (first) {
    first = false;
    window.__sfAuthResolve(api);
  }
  document.dispatchEvent(new CustomEvent("sf:auth", { detail: { user } }));
});
