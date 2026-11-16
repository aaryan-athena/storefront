# Storefront

An eligibility assessment for public funding programs available to businesses in Ontario.
A business owner answers ten questions; Storefront checks the answers against the published
rules of 94 municipal, provincial and federal programs and lists the ones that fit, ranked
by expected value relative to the effort of applying.

## Run it locally

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python app.py          # http://127.0.0.1:5000
.venv\Scripts\python -m pytest -q    # tests
```

## Deploy

The app server is stateless (accounts and saved answers live in Firebase), so any Python host works.
Set the variables from `.env.example` in the host's environment.

- **Render (recommended to start):** push to GitHub, then in Render choose *New → Blueprint* and pick
  the repo. `render.yaml` sets the build, start command and `/healthz` health check.
- **Google Cloud Run (production, Canadian region):** `gcloud run deploy storefront --source . --region northamerica-northeast2 --allow-unauthenticated`
  builds from the `Dockerfile`; `northamerica-northeast2` is Toronto.
- **Anywhere else with Docker:** `docker build -t storefront . && docker run -p 8080:8080 storefront`.

Run a production server locally on Windows: `.venv\Scripts\waitress-serve --port=8000 app:app`.

## Layout

| Path | What it is |
|---|---|
| `engine/data.py` | Vocabularies, the Ontario postal-code (FSA) table and every program's rules. **Edit programs here.** |
| `engine/matching.py` | The matching engine: rule evaluation, scoring, validation, postal-code lookup. |
| `engine/catalogue.py` | Program categories, plain-language rule summaries and site stats. |
| `engine/allocator.py` | Part 2, the grant allocator (ported unchanged from the notebook, plus labels). |
| `engine/allocation_api.py` | Validates allocator JSON and serializes its results. |
| `accounts.py` | Optional Firebase Admin: ID-token checks and the allocator's learning records. |
| `app.py` | Flask app: pages plus the JSON API. |
| `templates/allocate.html` | `/allocate`: form, "check these figures", the allocation, "cannot allocate yet". |
| `templates/auth/` | Sign in, create account, reset password, email-link actions. |
| `templates/dashboard.html`, `account.html`, `privacy.html` | Dashboard, account settings, privacy notice. |
| `static/js/auth.js` | Firebase init, nav state, per-account storage (Firestore `users/{uid}`). |
| `static/js/account.js` | Behaviour of the account pages. |
| `static/js/allocate.js` | Allocation planner views. |
| `static/css/platform.css` | Styles for the accounts and the planner. |
| `firestore.rules` | Firestore security rules. |
| `templates/landing.html` | Home page `/`: hero, stats, how it works, coverage, FAQ. |
| `templates/assess.html` | `/assess`: 3-step wizard and the results dashboard. |
| `templates/programs.html` | `/programs`: searchable, filterable catalogue of every program. |
| `templates/methodology.html` | `/methodology`: how matching and ranking work. |
| `static/css/storefront.css` | Base tokens and form/result components from `design/`. |
| `static/css/site.css` | Platform layer: nav, landing, catalogue, wizard, dashboard, animations. |
| `static/js/site.js` | Nav, scroll-reveal and count-up animations (all pages). |
| `static/js/storefront.js` | Wizard, live postal lookup, validation, results rendering and filters. |
| `static/js/catalogue.js` | Catalogue search and filters. |
| `design/` | Original UI mockups and design system (local only, git-ignored). |
| `storefront.py` | Original Colab notebook (local only, git-ignored; the app doesn't use it). |

## API

- `POST /api/match`: JSON answers in; ranked matches out (`422` with `errors[]` on invalid input).
- `GET /api/fsa/<code>`: describes a postal-code prefix, e.g. `/api/fsa/P3A`.
- `GET /api/programs`: the full program catalogue with rules.
- `POST /api/allocate`: grants, sector, head count and optional spending in; `status` is `ok`,
  `confirm` (unusual figures to confirm via `deliberate[]`), `rejected`, or `422` with `errors[]`.
- `DELETE /api/me/record`: removes the caller's learning record (Firebase ID token required).
- `GET /healthz`: health check.

Without an account, answers are evaluated in memory and never stored server-side. The browser keeps the current
answers in `sessionStorage` (this tab only) so a reload doesn't lose them; "Clear answers" wipes it.

Animations respect the operating system's "reduce motion" setting.
