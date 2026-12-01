# Storefront

An eligibility assessment for public funding programs available to businesses in Ontario.
A business owner answers ten questions; Storefront checks the answers against the published
rules of 365 municipal, provincial, federal and private programs and lists the ones that fit, ranked
by expected value relative to the effort of applying, then helps plan how to spend the money.

## Modules

| Page | Who | What it does |
|---|---|---|
| `/` , `/methodology`, `/privacy` | everyone | Landing page, how ranking and allocation work, privacy notice |
| `/login` | everyone | Sign in / create account / forgot password (Firebase Auth: email + password, Google). `/signin`, `/signup`, `/register` and `/reset` redirect here |
| `/dashboard`, `/account` | signed in | Both services at a glance; account settings (business name, password, learning record, delete account) |
| `/assess` | signed in | **Stage 1** - eligibility check against every program |
| `/allocate` | signed in | **Stage 2** - splits expected grant money across payroll, compliance, overhead, direct materials and discretionary costs (Bayesian priors from the StatCan cost table; six industry groups). Opt-in learning records let the targets learn from businesses doing well |
| `/programs` | signed in | Searchable catalogue |
| `/admin` | admins | Edit programs and intake dates ("duration"), hide/delete/create programs, **Seed Firestore** |

## Firebase setup (once)

1. Create a project at <https://console.firebase.google.com>.
2. **Authentication > Sign-in method:** enable *Email/Password* and (optional) *Google*.
   Under *Settings > Authorized domains* add your production domain (localhost is there already).
3. **Firestore Database:** create it (production mode), then publish the rules in `firestore.rules`.
4. **Project settings > General > Your apps:** add a *Web app*; copy its config values.
5. **Project settings > Service accounts:** *Generate new private key*; save the JSON next to the
   project as `firebase-service-account.json` (git-ignored).
6. `copy .env.example .env` and fill in the values. Put admin emails in `ADMIN_EMAILS`.
7. Start the app, sign in with an admin account, open **Admin** and press **Seed Firestore**.

Until Firestore is seeded the platform runs on the bundled data (read-only). After seeding,
Firestore is the source of truth and every edit in the admin panel goes live within
`GRANTS_CACHE_SECONDS` (default 60).

**Admins** are users whose *verified* email is in `ADMIN_EMAILS`, or who have the custom claim
`{"admin": true}`. Email/password accounts must click the verification email first (then sign in again).

## Run it locally

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python app.py          # http://127.0.0.1:5000  (reads .env)
.venv\Scripts\python -m pytest -q    # tests
```

No Firebase project yet? Set `DEV_FAKE_AUTH=1` (and `ADMIN_EMAILS=you@example.com`) in `.env` for a
local-only sign-in form and an in-memory program store. Never use it in production.

## Deploy

The app server keeps no local state (programs, saved answers and learning records live in Firestore; sessions in signed cookies), so any Python host works. Set the variables from `.env.example` in the host's environment.

- **Render (recommended to start):** push to GitHub, then in Render choose *New → Blueprint* and pick
  the repo. `render.yaml` sets the build, start command and `/healthz` health check, and lists the
  Firebase variables to enter in the dashboard. Paste the service-account JSON into
  `FIREBASE_SERVICE_ACCOUNT_JSON` (a secret), and add the Render domain to Firebase's authorized domains.
- **Google Cloud Run (production, Canadian region):** `gcloud run deploy storefront --source . --region northamerica-northeast2 --allow-unauthenticated`
  builds from the `Dockerfile`; `northamerica-northeast2` is Toronto.
- **Anywhere else with Docker:** `docker build -t storefront . && docker run -p 8080:8080 storefront`.

Run a production server locally on Windows: `.venv\Scripts\waitress-serve --port=8000 app:app`.

## Layout

| Path | What it is |
|---|---|
| `engine/data.py` | Bundled seed data: vocabularies, FSA table, places, 365 programs, intake dates (from `storefront_new.py`). |
| `engine/matching.py` | Stage 1 matching engine. |
| `engine/clock.py` | Ontario-time clock and live open/closed status from intake windows. |
| `engine/allocator.py` | Stage 2 allocator, copied verbatim from the notebook. |
| `engine/stage2.py` | Stage 2 web adapter: the six industry options, bucket labels, input parsing. |
| `engine/validation.py` | Checks every program before it is saved (rules, vocabularies, dates). |
| `engine/seed.py` / `engine/catalogue.py` | Firestore seed documents; catalogue helpers. |
| `services/` | `.env` settings, Firebase init, grant store (Firestore + cache), authentication, per-account data (`userdata.py`: saved answers, learning records). |
| `app.py` | Flask routes: pages, auth, Stage 1/2 APIs, admin API. |
| `templates/`, `static/` | Pages, styles and scripts (`auth.js` sign-in, `account.js` account settings, `allocate.js`, `admin.js`, ...). |
| `firestore.rules` | Deny-all client rules (the server uses the Admin SDK). |

## API (signed-in session cookie required)

- `POST /api/match` - Stage 1 answers in; ranked matches out (`422` with `errors[]`).
- `POST /api/allocate` - Stage 2 inputs in; `{kind: "recommendation" | "confirm" | "rejected"}` out.
- `GET /api/fsa/<code>`, `GET /api/programs`.
- The signed-in account's own data: `GET/PUT /api/me/answers/<register|allocator>`, `POST /api/me/opened/<service>`,
  `PUT /api/me/profile`, `DELETE /api/me/record` (learning record), `POST /api/me/delete` (needs a fresh sign-in).
- Admin: `GET/PUT/DELETE /api/admin/grants[/<id>]`, `POST /api/admin/seed`.
- `GET /healthz` (public).

Answers are saved to the signed-in account (Firestore `users/{uid}`) so coming back doesn't mean starting over; deleting the account removes them. The browser keeps the current
answers in `sessionStorage` (this tab only) so a reload doesn't lose them; "Clear answers" wipes it.

Animations respect the operating system's "reduce motion" setting.
