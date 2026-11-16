"""Storefront web platform.

Serves the eligibility questionnaire (Part 1), the grant allocator (Part 2), the account pages and
the methodology, and exposes both Python engines as a small JSON API.

Sign-in uses Firebase Authentication in the browser; its web config is read from .env (see
.env.example). Without it the tools still work and the account pages say sign-in is unavailable.

Run locally:  python app.py   (then open http://127.0.0.1:5000)
"""

import datetime
import os

from dotenv import load_dotenv
from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

load_dotenv()  # before anything reads os.environ

import engine  # noqa: E402
from accounts import Accounts  # noqa: E402
from engine import allocation_api  # noqa: E402
from engine.allocator import CATEGORIES, CATEGORY_LABELS  # noqa: E402
from engine.catalogue import KINDS, LEVELS, catalogue, site_stats  # noqa: E402

app = Flask(__name__)
app.json.sort_keys = False

# Firebase web config: public by design (it identifies the project, it does not grant access).
FIREBASE_WEB = {
    "apiKey": os.environ.get("FIREBASE_API_KEY", ""),
    "authDomain": os.environ.get("FIREBASE_AUTH_DOMAIN", ""),
    "projectId": os.environ.get("FIREBASE_PROJECT_ID", ""),
    "storageBucket": os.environ.get("FIREBASE_STORAGE_BUCKET", ""),
    "messagingSenderId": os.environ.get("FIREBASE_MESSAGING_SENDER_ID", ""),
    "appId": os.environ.get("FIREBASE_APP_ID", ""),
}
AUTH_ENABLED = all(FIREBASE_WEB[k] for k in ("apiKey", "authDomain", "projectId", "appId"))
SUPPORT_EMAIL = os.environ.get("SUPPORT_EMAIL", "").strip()
accounts = Accounts(os.environ.get("FIREBASE_SERVICE_ACCOUNT"))

# Allocator vocabularies, shared with the templates and the browser.
BUCKETS = {
    "payroll": ("Payroll", "Wages, salaries, benefits and payroll taxes."),
    "compliance": ("Compliance", "Insurance, licences, permits, inspections, accounting and legal filings."),
    "overhead": ("Overhead", "Rent, utilities, phone and internet, software, repairs and upkeep."),
    "direct": ("Direct materials", "Stock, ingredients, parts and supplies that go into what you sell."),
    "discretionary": ("Discretionary", "Marketing, training, events, upgrades: spending you could defer."),
}
assert tuple(BUCKETS) == CATEGORIES and all(BUCKETS[c][0] == CATEGORY_LABELS[c] for c in CATEGORIES)

LIST_FIELDS = ("ownership", "expenses")

# Shape of each form question, so the templates are generated from the engine's vocabularies.
FORM = {
    "org_types": engine.ORG_TYPES,
    "sectors": engine.SECTORS,
    "premises": engine.PREMISES,
    "revenue_bands": engine.REVENUE_BANDS,
    "age_bands": engine.AGE_BANDS,
    "ownership": engine.OWNERSHIP,
    "expenses": engine.EXPENSES,
}


def page_context(active=""):
    return {
        "active": active,
        "stats": site_stats(),
        "form": FORM,
        "program_count": len(engine.GRANTS),
        "data_current_as_of": engine.DATA_CURRENT_AS_OF,
        "current_year": datetime.date.today().year,
        "firebase_config": FIREBASE_WEB if AUTH_ENABLED else None,
        "auth_enabled": AUTH_ENABLED,
        "learning_enabled": accounts.enabled,
        "support_email": SUPPORT_EMAIL,
        "buckets": BUCKETS,
    }


@app.after_request
def no_store_for_api(resp):
    # Results contain the applicant's answers; keep them out of shared caches.
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return resp


@app.get("/")
def landing():
    return render_template("landing.html", **page_context("home"))


@app.get("/assess")
def assess():
    return render_template("assess.html", **page_context("assess"))


@app.get("/programs")
def programs():
    return render_template("programs.html", programs=catalogue(), levels=LEVELS, kinds=KINDS,
                           **page_context("programs"))


@app.get("/methodology")
def methodology():
    return render_template("methodology.html", standalone=True, **page_context("methodology"))


@app.get("/allocate")
def allocate():
    return render_template("allocate.html", **page_context("allocate"))


@app.get("/privacy")
def privacy():
    return render_template("privacy.html", **page_context("privacy"))


# ---- account pages (behaviour lives in static/js/account.js; Firebase does the work) ----
@app.get("/signin")
def signin():
    return render_template("auth/signin.html", **page_context("signin"))


@app.get("/signup")
def signup():
    return render_template("auth/signup.html", **page_context("signup"))


@app.get("/reset")
def reset():
    return render_template("auth/reset.html", **page_context("reset"))


@app.get("/auth/action")
def auth_action():
    """Target for Firebase email links (set it as the custom action URL in the Firebase console)."""
    return render_template("auth/action.html", **page_context("action"))


@app.get("/dashboard")
def dashboard():
    return render_template("dashboard.html", **page_context("dashboard"))


@app.get("/account")
def account():
    return render_template("account.html", **page_context("account"))


@app.get("/login")
@app.get("/register")
def auth_aliases():
    return redirect(url_for("signin" if request.path == "/login" else "signup"), 301)


@app.errorhandler(404)
def not_found(err):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Not found"}), 404
    return render_template("404.html", **page_context()), 404


@app.post("/api/match")
def api_match():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        abort(400, description="Expected a JSON object.")
    for key in LIST_FIELDS:
        if not isinstance(payload.get(key, []), list):
            payload[key] = []
    result = engine.run_assessment(payload)
    return jsonify(result), (422 if "errors" in result else 200)


@app.get("/api/fsa/<code>")
def api_fsa(code):
    return jsonify(engine.lookup_fsa(code[:3]))


@app.get("/api/programs")
def api_programs():
    """Public catalogue of programs (rules included) for transparency and reuse."""
    keep = ("id", "name", "body", "level", "instrument", "how_you_get_it", "amount_text", "url",
            "rules", "check_first", "status", "last_verified")
    return jsonify({"data_current_as_of": engine.DATA_CURRENT_AS_OF,
                    "programs": [{k: g[k] for k in keep} for g in engine.GRANTS]})


@app.post("/api/allocate")
def api_allocate():
    """Split grant money across the five cost buckets (Part 2).

    Signed-in callers who set `learn: true` and answer both performance questions leave one
    anonymous learning record per account; nothing else about the request is kept.
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        abort(400, description="Expected a JSON object.")
    response, record = allocation_api.run(payload, engine.SECTORS, accounts.belief_for)
    if response["status"] == "invalid":
        return jsonify(response), 422
    response["saved_for_learning"] = False
    if record is not None and payload.get("learn") is True and accounts.enabled:
        uid = accounts.uid_from_header(request.headers.get("Authorization"))
        if uid:
            try:
                accounts.save_record(uid, record)
                response["saved_for_learning"] = True
            except Exception:
                app.logger.exception("could not save a learning record")
    return jsonify(response)


@app.delete("/api/me/record")
def api_delete_record():
    """Remove this account's learning record (called when the account is deleted)."""
    if not accounts.enabled:
        return "", 204
    uid = accounts.uid_from_header(request.headers.get("Authorization"))
    if not uid:
        return jsonify({"error": "Sign in again to do this."}), 401
    accounts.delete_record(uid)
    return "", 204


@app.get("/healthz")
def healthz():
    return {"ok": True, "programs": len(engine.GRANTS)}


@app.errorhandler(400)
def bad_request(err):
    return jsonify({"error": getattr(err, "description", "Bad request")}), 400


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("FLASK_DEBUG") == "1")
